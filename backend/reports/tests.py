import sys
from datetime import date, datetime
from decimal import Decimal
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import AdminProfile, CustomUser, LecturerProfile, StudentProfile
from courses.models import (
    AcademicSession,
    Course,
    CourseAllocation,
    Enrollment,
    Programme,
)
from results.models import CumulativeGPA, Result, SemesterGPA, SemesterResultBatch
from .models import AnnualProgressReport


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class APRResubmissionAndPermissionsTests(APITestCase):
    def setUp(self):
        self.session = AcademicSession.objects.create(
            name='2025/2026',
            department_fee='1000.00',
            start_date='2025-09-01',
            end_date='2026-07-31',
            is_current=True,
        )
        self.lecturer_user = CustomUser.objects.create_user(
            email='apr-supervisor@example.com',
            password='test-password',
            first_name='Amina',
            last_name='Supervisor',
            role=CustomUser.Role.LECTURER,
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user,
            staff_id='APR-SUP-001',
            status=LecturerProfile.Status.ACTIVE,
        )
        self.student_user = CustomUser.objects.create_user(
            email='apr-student@example.com',
            password='test-password',
            first_name='Bala',
            last_name='Student',
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number='APR-PHD-001',
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
            supervisor=self.lecturer,
        )
        self.coordinator = CustomUser.objects.create_user(
            email='apr-coordinator@example.com',
            password='test-password',
            first_name='Chika',
            last_name='Coordinator',
            role=CustomUser.Role.ADMIN,
        )
        AdminProfile.objects.create(
            user=self.coordinator,
            admin_role=AdminProfile.AdminRole.PG_COORDINATOR,
        )
        self.apr = AnnualProgressReport.objects.create(
            student=self.student,
            session=self.session,
            year_of_study=1,
            research_progress='Initial progress.',
            training_activities='Research seminar.',
            next_year_plan='Continue research.',
            status=AnnualProgressReport.Status.DRAFT,
        )
        self.client = APIClient()
        self.detail_url = reverse(
            'reports:apr_detail',
            kwargs={'pk': self.apr.pk},
        )
        self.submit_url = reverse(
            'reports:apr_submit',
            kwargs={'pk': self.apr.pk},
        )
        self.endorse_url = reverse(
            'reports:apr_endorse',
            kwargs={'pk': self.apr.pk},
        )
        self.approve_url = reverse(
            'reports:apr_approve',
            kwargs={'pk': self.apr.pk},
        )

    def _submit(self):
        self.client.force_authenticate(self.student_user)
        response = self.client.post(self.submit_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.SUBMITTED)

    def _endorse(self):
        self.client.force_authenticate(self.lecturer_user)
        response = self.client.post(self.endorse_url, {'comments': 'Reviewed.'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.apr.refresh_from_db()
        self.assertEqual(
            self.apr.status,
            AnnualProgressReport.Status.SUPERVISOR_ENDORSED,
        )

    def _reject(self):
        self.client.force_authenticate(self.coordinator)
        response = self.client.post(
            self.approve_url,
            {'action': 'reject', 'comments': 'Please revise the methodology.'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.REJECTED)

    def _edit(self):
        self.client.force_authenticate(self.student_user)
        return self.client.patch(
            self.detail_url,
            {
                'year_of_study': 2,
                'research_progress': 'Revised research progress.',
            },
            format='json',
        )

    def test_student_can_edit_own_rejected_apr(self):
        self._submit()
        self._endorse()
        self._reject()

        response = self._edit()

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.DRAFT)
        self.assertEqual(self.apr.year_of_study, 2)
        self.assertEqual(self.apr.research_progress, 'Revised research progress.')

    def test_rejected_apr_can_be_edited_and_resubmitted(self):
        self._submit()
        self._endorse()
        self._reject()

        edit_response = self._edit()
        self.assertEqual(edit_response.status_code, status.HTTP_200_OK, edit_response.data)
        self.assertEqual(edit_response.data['status'], AnnualProgressReport.Status.DRAFT)

        submit_response = self.client.post(self.submit_url)
        self.assertEqual(submit_response.status_code, status.HTTP_200_OK, submit_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.SUBMITTED)

    def test_rejected_apr_full_reject_edit_resubmit_endorse_approve_lifecycle(self):
        self._submit()
        self._endorse()
        self._reject()

        edit_response = self._edit()
        self.assertEqual(edit_response.status_code, status.HTTP_200_OK, edit_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.DRAFT)

        submit_response = self.client.post(self.submit_url)
        self.assertEqual(submit_response.status_code, status.HTTP_200_OK, submit_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.SUBMITTED)

        self.client.force_authenticate(self.lecturer_user)
        endorse_response = self.client.post(
            self.endorse_url,
            {'comments': 'Revisions accepted.'},
            format='json',
        )
        self.assertEqual(endorse_response.status_code, status.HTTP_200_OK, endorse_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(
            self.apr.status,
            AnnualProgressReport.Status.SUPERVISOR_ENDORSED,
        )

        self.client.force_authenticate(self.coordinator)
        approve_response = self.client.post(
            self.approve_url,
            {'action': 'approve', 'comments': 'Approved.'},
            format='json',
        )
        self.assertEqual(approve_response.status_code, status.HTTP_200_OK, approve_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(
            self.apr.status,
            AnnualProgressReport.Status.COORDINATOR_APPROVED,
        )
        self.assertTrue(self.apr.progression_cleared)
        self.assertEqual(self.apr.coordinator, self.coordinator.admin_profile)

    def test_lecturer_and_admin_cannot_patch_apr(self):
        self.client.raise_request_exception = False
        for user in (self.lecturer_user, self.coordinator):
            with self.subTest(user=user.role):
                self.client.force_authenticate(user)
                response = self.client.patch(
                    self.detail_url,
                    {'research_progress': 'Unauthorized edit.'},
                    format='json',
                )
                self.assertEqual(
                    response.status_code,
                    status.HTTP_403_FORBIDDEN,
                    response.content,
                )

        self.apr.refresh_from_db()
        self.assertEqual(self.apr.research_progress, 'Initial progress.')

    def test_inactive_student_cannot_patch_apr(self):
        self.student.status = StudentProfile.Status.SUSPENDED
        self.student.save(update_fields=['status'])
        self.client.force_authenticate(self.student_user)
        self.client.raise_request_exception = False

        response = self.client.patch(
            self.detail_url,
            {'research_progress': 'Unauthorized edit.'},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
            response.content,
        )
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.research_progress, 'Initial progress.')

    def test_student_cannot_patch_another_students_apr(self):
        other_user = CustomUser.objects.create_user(
            email='other-apr-student@example.com',
            password='test-password',
            role=CustomUser.Role.STUDENT,
        )
        StudentProfile.objects.create(
            user=other_user,
            programme=StudentProfile.Programme.PHD,
            matric_number='APR-PHD-002',
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(other_user)

        response = self.client.patch(
            self.detail_url,
            {'research_progress': 'Unauthorized edit.'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.research_progress, 'Initial progress.')

    def test_student_cannot_edit_submitted_or_approved_apr(self):
        self.client.force_authenticate(self.student_user)

        for apr_status in (
            AnnualProgressReport.Status.SUBMITTED,
            AnnualProgressReport.Status.SUPERVISOR_ENDORSED,
            AnnualProgressReport.Status.COORDINATOR_APPROVED,
        ):
            with self.subTest(apr_status=apr_status):
                self.apr.status = apr_status
                self.apr.save(update_fields=['status'])

                response = self.client.patch(
                    self.detail_url,
                    {'research_progress': 'Unauthorized edit.'},
                    format='json',
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                    response.content,
                )
                self.apr.refresh_from_db()
                self.assertEqual(self.apr.status, apr_status)
                self.assertEqual(self.apr.research_progress, 'Initial progress.')

    def test_hod_cannot_approve_apr_as_pg_coordinator(self):
        hod_user = CustomUser.objects.create_user(
            email='apr-hod@example.com',
            password='test-password',
            role=CustomUser.Role.ADMIN,
        )
        AdminProfile.objects.create(
            user=hod_user,
            admin_role=AdminProfile.AdminRole.HOD,
        )
        self.apr.status = AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        self.apr.save(update_fields=['status'])
        self.client.force_authenticate(hod_user)

        response = self.client.post(
            self.approve_url,
            {'action': 'approve'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.apr.refresh_from_db()
        self.assertEqual(
            self.apr.status,
            AnnualProgressReport.Status.SUPERVISOR_ENDORSED,
        )
        self.assertFalse(self.apr.progression_cleared)
        self.assertIsNone(self.apr.coordinator)

    def test_invalid_year_of_study_returns_bad_request(self):
        self.client.force_authenticate(self.student_user)
        self.client.raise_request_exception = False

        for year_of_study in ('not-a-number', -1, 32768):
            with self.subTest(year_of_study=year_of_study):
                response = self.client.patch(
                    self.detail_url,
                    {'year_of_study': year_of_study},
                    format='json',
                )
                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                    response.content,
                )

    def test_valid_draft_editing_and_existing_workflow_are_preserved(self):
        self.client.force_authenticate(self.student_user)
        self.client.raise_request_exception = False
        edit_response = self.client.patch(
            self.detail_url,
            {
                'year_of_study': 2,
                'research_progress': 'Updated draft.',
            },
            format='json',
        )

        self.assertEqual(
            edit_response.status_code,
            status.HTTP_200_OK,
            edit_response.content,
        )
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.DRAFT)
        self.assertEqual(self.apr.year_of_study, 2)

        self._submit()
        self._endorse()
        self.client.force_authenticate(self.coordinator)
        approve_response = self.client.post(
            self.approve_url,
            {'action': 'approve'},
            format='json',
        )
        self.assertEqual(approve_response.status_code, status.HTTP_200_OK, approve_response.data)
        self.apr.refresh_from_db()
        self.assertEqual(
            self.apr.status,
            AnnualProgressReport.Status.COORDINATOR_APPROVED,
        )

    def test_patch_cannot_set_privileged_workflow_status(self):
        self.client.force_authenticate(self.student_user)

        response = self.client.patch(
            self.detail_url,
            {
                'research_progress': 'Updated without changing workflow status.',
                'status': AnnualProgressReport.Status.COORDINATOR_APPROVED,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.apr.refresh_from_db()
        self.assertEqual(self.apr.status, AnnualProgressReport.Status.DRAFT)
        self.assertFalse(self.apr.progression_cleared)
        self.assertIsNone(self.apr.coordinator)

    def test_apr_serializer_includes_supervisor_name(self):
        self.client.force_authenticate(self.student_user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data['supervisor_name'], 'Amina Supervisor')


@override_settings(SECURE_SSL_REDIRECT=False)
class TranscriptViewTests(APITestCase):
    def setUp(self):
        self.student_user = CustomUser.objects.create_user(
            email="transcript-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
            first_name="Ada",
            last_name="Student",
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.MSC,
            matric_number="TRANSCRIPT/001",
            admission_year=2024,
            status=StudentProfile.Status.ACTIVE,
        )
        lecturer_user = CustomUser.objects.create_user(
            email="transcript-lecturer@example.com",
            password="test-password",
            role=CustomUser.Role.LECTURER,
        )
        self.lecturer = LecturerProfile.objects.create(
            user=lecturer_user,
            staff_id="TRANSCRIPT-001",
            status=LecturerProfile.Status.ACTIVE,
        )
        self.session = AcademicSession.objects.create(
            name="2024/2025",
            department_fee="1000.00",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 7, 31),
        )
        self.programme = Programme.objects.create(
            name="Transcript Test Programme",
            programme_type=Programme.ProgrammeType.MSC,
            duration_years=2,
        )
        self.course = Course.objects.create(
            code="TRN801",
            title="Transcript Test Course",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=self.programme,
        )
        allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=self.course,
            session=self.session,
            semester=Course.Semester.FIRST,
        )
        enrollment = Enrollment.objects.create(
            student=self.student,
            allocation=allocation,
            status=Enrollment.Status.APPROVED,
        )
        self.batch = SemesterResultBatch.objects.create(
            session=self.session,
            semester=Course.Semester.FIRST,
            programme_type=Programme.ProgrammeType.MSC,
        )
        self.result = Result.objects.create(
            enrollment=enrollment,
            batch=self.batch,
            score=Decimal("91.00"),
        )
        self.batch.status = SemesterResultBatch.Status.APPROVED
        self.batch.save(update_fields=["status"])
        self.semester_gpa = SemesterGPA.objects.create(
            student=self.student,
            session=self.session,
            semester=Course.Semester.FIRST,
            gpa=Decimal("5.00"),
            total_credit_units=3,
            total_quality_points=15,
        )
        self.cgpa = CumulativeGPA.objects.create(
            student=self.student,
            cgpa=Decimal("5.00"),
            classification="Distinction",
            total_credit_units_earned=3,
            total_quality_points=15,
        )
        self.client.force_authenticate(user=self.student_user)
        self.url = reverse("reports:transcript")

    @staticmethod
    def fake_weasyprint_module(write_pdf):
        class FakeHTML:
            def __init__(self, string):
                self.string = string

            def write_pdf(self):
                return write_pdf(self.string)

        module = ModuleType("weasyprint")
        module.HTML = FakeHTML
        return module

    def test_import_error_returns_service_unavailable(self):
        with patch.dict(sys.modules, {"weasyprint": None}):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data, {"detail": "PDF generation unavailable."})

    def test_oserror_while_rendering_pdf_returns_service_unavailable(self):
        def raise_oserror(_html):
            raise OSError("Pango library unavailable")

        module = self.fake_weasyprint_module(raise_oserror)
        with patch.dict(sys.modules, {"weasyprint": module}):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data, {"detail": "PDF generation unavailable."})

    def test_transcript_rejects_inactive_student(self):
        self.student.status = StudentProfile.Status.SUSPENDED
        self.student.save(update_fields=["status"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_transcript_excludes_results_from_unapproved_batches(self):
        pending_course = Course.objects.create(
            code="TRN803",
            title="Pending Transcript Course",
            credit_units=3,
            semester=Course.Semester.SECOND,
            programme=self.programme,
        )
        pending_allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=pending_course,
            session=self.session,
            semester=Course.Semester.SECOND,
        )
        pending_enrollment = Enrollment.objects.create(
            student=self.student,
            allocation=pending_allocation,
            status=Enrollment.Status.APPROVED,
        )
        pending_batch = SemesterResultBatch.objects.create(
            session=self.session,
            semester=Course.Semester.SECOND,
            programme_type=Programme.ProgrammeType.MSC,
        )
        Result.objects.create(
            enrollment=pending_enrollment,
            batch=pending_batch,
            score=Decimal("75.00"),
        )

        rendered_html = []
        module = self.fake_weasyprint_module(
            lambda html: rendered_html.append(html) or b"%PDF-1.4 test document"
        )
        with patch.dict(sys.modules, {"weasyprint": module}):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(self.course.code, rendered_html[0])
        self.assertNotIn(pending_course.code, rendered_html[0])
        self.assertNotIn(pending_course.title, rendered_html[0])

    def test_successful_pdf_response_keeps_download_headers_and_content(self):
        later_session = AcademicSession.objects.create(
            name="2025/2026",
            department_fee="1000.00",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 7, 31),
        )
        later_course = Course.objects.create(
            code="TRN802",
            title="Later Transcript Course",
            credit_units=4,
            semester=Course.Semester.FIRST,
            programme=self.programme,
        )
        later_allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=later_course,
            session=later_session,
            semester=Course.Semester.FIRST,
        )
        later_enrollment = Enrollment.objects.create(
            student=self.student,
            allocation=later_allocation,
            status=Enrollment.Status.APPROVED,
        )
        later_batch = SemesterResultBatch.objects.create(
            session=later_session,
            semester=Course.Semester.FIRST,
            programme_type=Programme.ProgrammeType.MSC,
        )
        Result.objects.create(
            enrollment=later_enrollment,
            batch=later_batch,
            score=Decimal("87.00"),
        )
        later_batch.status = SemesterResultBatch.Status.APPROVED
        later_batch.save(update_fields=["status"])
        SemesterGPA.objects.create(
            student=self.student,
            session=later_session,
            semester=Course.Semester.FIRST,
            gpa=Decimal("4.50"),
            total_credit_units=4,
            total_quality_points=18,
        )

        rendered_html = []
        module = self.fake_weasyprint_module(
            lambda html: rendered_html.append(html) or b"%PDF-1.4 test document"
        )
        generated_at = timezone.make_aware(datetime(2026, 3, 4, 5, 6))
        with (
            patch.dict(sys.modules, {"weasyprint": module}),
            patch("reports.views.timezone.now", return_value=generated_at),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="transcript_TRANSCRIPT/001.pdf"',
        )
        self.assertEqual(response.content, b"%PDF-1.4 test document")
        rendered = rendered_html[0]
        self.assertIn(self.course.code, rendered)
        self.assertIn(self.course.title, rendered)
        self.assertIn(later_course.code, rendered)
        self.assertIn(later_course.title, rendered)
        self.assertLess(rendered.index(self.course.code), rendered.index(later_course.code))
        self.assertNotIn("No approved results yet", rendered)
        self.assertIn("Generated 04 Mar 2026, 05:06.", rendered)

    def test_transcript_template_renders_realistic_context_without_weasyprint(self):
        semester = SimpleNamespace(
            session=self.session,
            semester=Course.Semester.FIRST,
            results=[self.result],
            gpa=self.semester_gpa,
        )
        rendered = render_to_string(
            "reports/transcript.html",
            {
                "student": self.student,
                "semesters": [semester],
                "cgpa": self.cgpa,
                "generated_at": timezone.now(),
            },
        )

        self.assertIn("ADA STUDENT", rendered)
        self.assertIn(self.student.matric_number, rendered)
        self.assertIn(self.course.code, rendered)
        self.assertIn(self.course.title, rendered)
        self.assertIn("5.00", rendered)


class APRSessionSelectionTests(APITestCase):
    def setUp(self):
        self.before_admission_session = AcademicSession.objects.create(
            name="2021/2022",
            department_fee="1000.00",
            start_date=date(2021, 9, 1),
            end_date=date(2022, 7, 31),
        )
        self.older_session = AcademicSession.objects.create(
            name="2023/2024",
            department_fee="1000.00",
            start_date=date(2023, 9, 1),
            end_date=date(2024, 7, 31),
        )
        self.previous_session = AcademicSession.objects.create(
            name="2024/2025",
            department_fee="1000.00",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 7, 31),
        )
        self.current_session = AcademicSession.objects.create(
            name="2025/2026",
            department_fee="1000.00",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 7, 31),
            is_current=True,
        )
        self.student_user = CustomUser.objects.create_user(
            email="apr-session-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="APR-SESSION-PHD-001",
            admission_year=2023,
            status=StudentProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(self.student_user)
        self.create_url = reverse("reports:apr_create")

    def _post_apr(self, session=None, **extra_fields):
        data = {
            "research_progress": "Research progress.",
            "training_activities": "Research seminar.",
            "next_year_plan": "Continue research.",
        }
        if session is not None:
            data["session"] = session.pk
        data.update(extra_fields)
        return self.client.post(self.create_url, data, format="json")

    def test_student_can_create_apr_for_immediately_preceding_session(self):
        response = self._post_apr(self.previous_session)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        apr = AnnualProgressReport.objects.get(student=self.student)
        self.assertEqual(apr.session, self.previous_session)
        self.assertEqual(apr.year_of_study, 2)

    def test_student_can_create_apr_for_current_session(self):
        response = self._post_apr(self.current_session)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        apr = AnnualProgressReport.objects.get(student=self.student)
        self.assertEqual(apr.session, self.current_session)

    def test_year_of_study_is_calculated_from_admission_year(self):
        response = self._post_apr(self.current_session)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        apr = AnnualProgressReport.objects.get(student=self.student)
        self.assertEqual(apr.year_of_study, 3)

    def test_incorrect_client_supplied_year_of_study_is_rejected(self):
        response = self._post_apr(self.current_session, year_of_study=1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(AnnualProgressReport.objects.filter(student=self.student).exists())

    def test_session_older_than_immediately_preceding_session_is_rejected(self):
        response = self._post_apr(self.older_session)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(AnnualProgressReport.objects.filter(student=self.student).exists())

    def test_session_before_student_admission_year_is_rejected(self):
        response = self._post_apr(self.before_admission_session)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(AnnualProgressReport.objects.filter(student=self.student).exists())

    def test_duplicate_apr_for_selected_session_is_rejected(self):
        first_response = self._post_apr(self.previous_session)
        self.assertEqual(
            first_response.status_code,
            status.HTTP_201_CREATED,
            first_response.data,
        )

        duplicate_response = self._post_apr(self.previous_session)

        self.assertEqual(
            duplicate_response.status_code,
            status.HTTP_400_BAD_REQUEST,
            duplicate_response.data,
        )
        self.assertEqual(
            AnnualProgressReport.objects.filter(
                student=self.student,
                session=self.previous_session,
            ).count(),
            1,
        )

    def test_omitting_session_defaults_to_current_session(self):
        response = self._post_apr()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        apr = AnnualProgressReport.objects.get(student=self.student)
        self.assertEqual(apr.session, self.current_session)
