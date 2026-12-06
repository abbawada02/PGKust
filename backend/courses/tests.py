import importlib
from datetime import date
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import clear_url_caches, reverse
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework.test import APITestCase

from accounts.models import CustomUser, LecturerProfile, StudentProfile
from fees.models import FeePayment
from notifications.models import Notification
from pgms import urls as project_urls
from reports.models import AnnualProgressReport
from results.models import Result, SemesterResultBatch
from .models import (
    AcademicSession, Course, CourseAllocation, CourseMaterial, Programme,
    Enrollment, Timetable,
)
from .serializers import CourseMaterialSerializer


class TimetableAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.session = AcademicSession.objects.create(
            name="2025/2026", is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 10, 1), end_date=date(2026, 7, 31),
        )
        self.programme = Programme.objects.create(
            name="Computer Science", programme_type="MSC", duration_years=2,
        )
        self.course = Course.objects.create(
            code="CSC701", title="Advanced Computing", credit_units=3,
            semester="FIRST", programme=self.programme,
        )
        self.other_course = Course.objects.create(
            code="CSC702", title="Research Methods", credit_units=3,
            semester="FIRST", programme=self.programme,
        )
        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            email="admin@example.com", password="test-password", role="ADMIN",
            first_name="Admin", last_name="User",
        )
        lecturer_user = user_model.objects.create_user(
            email="lecturer@example.com", password="test-password", role="LECTURER",
            first_name="Ada", last_name="Lecturer",
        )
        student_user = user_model.objects.create_user(
            email="student@example.com", password="test-password", role="STUDENT",
            first_name="Stu", last_name="Dent",
        )
        other_lecturer_user = user_model.objects.create_user(
            email="other@example.com", password="test-password", role="LECTURER",
            first_name="Other", last_name="Lecturer",
        )
        self.lecturer = LecturerProfile.objects.create(
            user=lecturer_user, staff_id="L001", status="ACTIVE",
        )
        self.other_lecturer = LecturerProfile.objects.create(
            user=other_lecturer_user, staff_id="L002", status="ACTIVE",
        )
        self.student = StudentProfile.objects.create(
            user=student_user, programme="MSC", matric_number="M001",
            admission_year=2025, status="ACTIVE",
        )
        self.allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer, course=self.course, session=self.session,
            semester="FIRST",
        )
        self.other_allocation = CourseAllocation.objects.create(
            lecturer=self.other_lecturer, course=self.other_course, session=self.session,
            semester="FIRST",
        )
        Enrollment.objects.create(
            student=self.student, allocation=self.allocation, status="APPROVED",
        )

    def test_admin_can_create_update_list_and_delete_timetable(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post("/api/courses/admin/timetable/", {
            "allocation": self.allocation.id, "day": "MON",
            "start_time": "09:00", "end_time": "11:00", "venue": "Room 1",
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        timetable_id = response.data["id"]
        listed = self.client.get("/api/courses/admin/timetable/")
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertEqual(len(listed.data), 1)
        updated = self.client.patch(
            f"/api/courses/admin/timetable/{timetable_id}/", {"venue": "Room 2"},
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data["venue"], "Room 2")
        deleted = self.client.delete(f"/api/courses/admin/timetable/{timetable_id}/")
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Timetable.objects.filter(pk=timetable_id).exists())

    def test_timetable_clash_is_rejected(self):
        self.client.force_authenticate(self.admin)
        payload = {
            "allocation": self.allocation.id, "day": "TUE",
            "start_time": "09:00", "end_time": "11:00", "venue": "Room 1",
        }
        self.assertEqual(
            self.client.post("/api/courses/admin/timetable/", payload).status_code,
            status.HTTP_201_CREATED,
        )
        payload["allocation"] = self.other_allocation.id
        payload["start_time"] = "10:00"
        self.assertEqual(
            self.client.post("/api/courses/admin/timetable/", payload).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_student_and_lecturer_receive_only_relevant_entries(self):
        Timetable.objects.create(
            allocation=self.allocation, day="MON",
            start_time="09:00", end_time="11:00", venue="Room 1",
        )
        Timetable.objects.create(
            allocation=self.other_allocation, day="TUE",
            start_time="09:00", end_time="11:00", venue="Room 2",
        )
        self.client.force_authenticate(self.student.user)
        student_response = self.client.get("/api/courses/timetable/")
        self.assertEqual(
            [item["allocation"] for item in student_response.data], [self.allocation.id]
        )
        self.client.force_authenticate(self.lecturer.user)
        lecturer_response = self.client.get("/api/courses/timetable/")
        self.assertEqual(
            [item["allocation"] for item in lecturer_response.data], [self.allocation.id]
        )

    def test_unauthenticated_user_cannot_view_or_manage_timetable(self):
        self.assertEqual(
            self.client.get("/api/courses/timetable/").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post("/api/courses/admin/timetable/", {}).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_non_admin_cannot_manage_timetable(self):
        self.client.force_authenticate(self.lecturer.user)
        self.assertEqual(
            self.client.get("/api/courses/admin/timetable/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_overlapping_classes_for_same_programme_and_semester_are_rejected(self):
        self.client.force_authenticate(self.admin)

        first = self.client.post("/api/courses/admin/timetable/", {
            "allocation": self.allocation.id,
            "day": "WED",
            "start_time": "09:00",
            "end_time": "11:00",
            "venue": "Room 1",
        })
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        second = self.client.post("/api/courses/admin/timetable/", {
            "allocation": self.other_allocation.id,
            "day": "WED",
            "start_time": "10:00",
            "end_time": "12:00",
            "venue": "Room 2",
        })
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_overlapping_classes_for_same_lecturer_are_rejected(self):
        self.client.force_authenticate(self.admin)

        first = self.client.post("/api/courses/admin/timetable/", {
            "allocation": self.allocation.id,
            "day": "THU",
            "start_time": "09:00",
            "end_time": "11:00",
            "venue": "Room 1",
        })
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        another_programme = Programme.objects.create(
            name="Information Technology",
            programme_type="MSC",
            duration_years=2,
        )
        another_course = Course.objects.create(
            code="ICT701",
            title="Information Systems",
            credit_units=3,
            semester="FIRST",
            programme=another_programme,
        )
        another_allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=another_course,
            session=self.session,
            semester="FIRST",
        )

        second = self.client.post("/api/courses/admin/timetable/", {
            "allocation": another_allocation.id,
            "day": "THU",
            "start_time": "10:00",
            "end_time": "12:00",
            "venue": "Room 2",
        })
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_different_programmes_and_lecturers_can_use_different_venues_at_same_time(self):
        self.client.force_authenticate(self.admin)

        first = self.client.post("/api/courses/admin/timetable/", {
            "allocation": self.allocation.id,
            "day": "FRI",
            "start_time": "09:00",
            "end_time": "11:00",
            "venue": "Room 1",
        })
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        another_programme = Programme.objects.create(
            name="Information Technology",
            programme_type="MSC",
            duration_years=2,
        )
        another_course = Course.objects.create(
            code="ICT702",
            title="Network Systems",
            credit_units=3,
            semester="FIRST",
            programme=another_programme,
        )
        another_allocation = CourseAllocation.objects.create(
            lecturer=self.other_lecturer,
            course=another_course,
            session=self.session,
            semester="FIRST",
        )

        second = self.client.post("/api/courses/admin/timetable/", {
            "allocation": another_allocation.id,
            "day": "FRI",
            "start_time": "09:00",
            "end_time": "11:00",
            "venue": "Room 2",
        })
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)

class EnrollmentRulesAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.older_session = AcademicSession.objects.create(
            name="B Older Session",
            department_fee="1000.00",
            start_date=date(2023, 9, 1),
            end_date=date(2024, 7, 31),
        )
        self.previous_session = AcademicSession.objects.create(
            name="Z Previous Session",
            department_fee="1000.00",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 7, 31),
        )
        self.current_session = AcademicSession.objects.create(
            name="A Current Session",
            is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 7, 31),
        )
        self.msc_programme = Programme.objects.create(
            name="Computer Science MSc",
            programme_type=Programme.ProgrammeType.MSC,
            duration_years=2,
        )
        self.phd_programme = Programme.objects.create(
            name="Computer Science PhD",
            programme_type=Programme.ProgrammeType.PHD,
            duration_years=4,
        )
        self.msc_course = Course.objects.create(
            code="ENR701",
            title="MSc Research Methods",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=self.msc_programme,
        )
        self.phd_course = Course.objects.create(
            code="ENR901",
            title="PhD Research Methods",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=self.phd_programme,
        )
        lecturer_user = CustomUser.objects.create_user(
            email="enrollment-lecturer@example.com",
            password="test-password",
            role=CustomUser.Role.LECTURER,
            first_name="Enrollment",
            last_name="Lecturer",
        )
        self.lecturer = LecturerProfile.objects.create(
            user=lecturer_user,
            staff_id="ENR-L001",
            status=LecturerProfile.Status.ACTIVE,
        )
        self.current_msc_allocation = self._create_allocation(
            self.msc_course, self.current_session
        )
        self.current_phd_allocation = self._create_allocation(
            self.phd_course, self.current_session
        )
        self.previous_msc_allocation = self._create_allocation(
            self.msc_course, self.previous_session
        )
        self.student_number = 0

    def _create_allocation(self, course, session):
        return CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=course,
            session=session,
            semester=Course.Semester.FIRST,
        )

    def _create_student(self, programme=StudentProfile.Programme.MSC, admission_year=2025):
        self.student_number += 1
        user = CustomUser.objects.create_user(
            email=f"enrollment-student-{self.student_number}@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
            first_name="Enrollment",
            last_name=f"Student {self.student_number}",
        )
        return StudentProfile.objects.create(
            user=user,
            programme=programme,
            matric_number=f"ENR{self.student_number:03}",
            admission_year=admission_year,
            status=StudentProfile.Status.ACTIVE,
        )

    def _approve_current_fee(self, student):
        return FeePayment.objects.create(
            student=student,
            academic_year=self.current_session.name,
            amount=self.current_session.department_fee,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.APPROVED,
        )

    def _create_apr(self, student, session, progression_cleared):
        return AnnualProgressReport.objects.create(
            student=student,
            session=session,
            year_of_study=1,
            research_progress="Progress",
            training_activities="Training",
            next_year_plan="Plan",
            status=AnnualProgressReport.Status.COORDINATOR_APPROVED,
            progression_cleared=progression_cleared,
        )

    def _enroll(self, student, allocation):
        self.client.force_authenticate(student.user)
        return self.client.post(
            reverse("courses:enroll"),
            {"allocation": allocation.pk},
            format="json",
        )

    def test_available_allocations_only_block_pending_and_approved_enrollments(self):
        cases = (
            (Enrollment.Status.REJECTED, False),
            (Enrollment.Status.PENDING, True),
            (Enrollment.Status.APPROVED, True),
        )

        for enrollment_status, expected_already_enrolled in cases:
            with self.subTest(status=enrollment_status):
                student = self._create_student()
                enrollment = Enrollment.objects.create(
                    student=student,
                    allocation=self.current_msc_allocation,
                    status=enrollment_status,
                )
                self.client.force_authenticate(student.user)

                response = self.client.get(reverse("courses:available_allocations"))

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                allocation_data = next(
                    (
                        item for item in response.data
                        if item["id"] == self.current_msc_allocation.pk
                    ),
                    None,
                )
                self.assertIsNotNone(allocation_data)
                self.assertEqual(
                    allocation_data["already_enrolled"],
                    expected_already_enrolled,
                )
                self.assertTrue(Enrollment.objects.filter(pk=enrollment.pk).exists())

    def test_student_cannot_enroll_in_non_current_session(self):
        student = self._create_student()
        self._approve_current_fee(student)

        response = self._enroll(student, self.previous_msc_allocation)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            Enrollment.objects.filter(
                student=student, allocation=self.previous_msc_allocation
            ).exists()
        )

    def test_enrollment_is_rejected_when_no_current_session_is_configured(self):
        self.current_session.is_current = False
        self.current_session.save(update_fields=["is_current"])
        student = self._create_student()

        response = self._enroll(student, self.current_msc_allocation)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["detail"],
            "No current academic session is configured.",
        )
        self.assertFalse(
            Enrollment.objects.filter(
                student=student, allocation=self.current_msc_allocation
            ).exists()
        )

    def test_enrollment_requires_approved_fee_for_exact_current_session(self):
        cases = [
            ("missing", None, None),
            ("pending current-session fee", self.current_session.name, FeePayment.Status.PENDING),
            ("rejected current-session fee", self.current_session.name, FeePayment.Status.REJECTED),
            ("approved fee for another session", self.previous_session.name, FeePayment.Status.APPROVED),
        ]

        for label, academic_year, fee_status in cases:
            with self.subTest(case=label):
                student = self._create_student()
                if fee_status is not None:
                    FeePayment.objects.create(
                        student=student,
                        academic_year=academic_year,
                        amount=self.current_session.department_fee,
                        payment_method=FeePayment.PaymentMethod.MANUAL,
                        status=fee_status,
                    )

                response = self._enroll(student, self.current_msc_allocation)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertFalse(
                    Enrollment.objects.filter(
                        student=student, allocation=self.current_msc_allocation
                    ).exists()
                )

    def test_approved_fee_for_exact_current_session_allows_enrollment(self):
        student = self._create_student()
        self._approve_current_fee(student)

        response = self._enroll(student, self.current_msc_allocation)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], Enrollment.Status.PENDING)

    def test_student_cannot_enroll_in_another_programme_type(self):
        cases = [
            (
                "MSc student in PhD course",
                StudentProfile.Programme.MSC,
                self.current_phd_allocation,
            ),
            (
                "PhD student in MSc course",
                StudentProfile.Programme.PHD,
                self.current_msc_allocation,
            ),
        ]

        for label, programme, allocation in cases:
            with self.subTest(case=label):
                student = self._create_student(programme=programme)
                self._approve_current_fee(student)

                response = self._enroll(student, allocation)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertFalse(
                    Enrollment.objects.filter(student=student, allocation=allocation).exists()
                )

    def test_continuing_phd_requires_cleared_apr_for_immediate_previous_session(self):
        cases = [
            ("no APR", None, None),
            ("APR only for older session", self.older_session, True),
            ("immediate previous APR is not cleared", self.previous_session, False),
        ]

        for label, apr_session, progression_cleared in cases:
            with self.subTest(case=label):
                student = self._create_student(
                    programme=StudentProfile.Programme.PHD,
                    admission_year=2024,
                )
                self._approve_current_fee(student)
                if apr_session is not None:
                    self._create_apr(student, apr_session, progression_cleared)

                response = self._enroll(student, self.current_phd_allocation)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertFalse(
                    Enrollment.objects.filter(
                        student=student, allocation=self.current_phd_allocation
                    ).exists()
                )

    def test_cleared_apr_for_immediate_previous_session_allows_continuing_phd(self):
        student = self._create_student(
            programme=StudentProfile.Programme.PHD,
            admission_year=2024,
        )
        self._approve_current_fee(student)
        self._create_apr(student, self.previous_session, progression_cleared=True)

        response = self._enroll(student, self.current_phd_allocation)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], Enrollment.Status.PENDING)

    def test_first_session_phd_is_exempt_from_previous_session_apr(self):
        student = self._create_student(
            programme=StudentProfile.Programme.PHD,
            admission_year=self.current_session.start_date.year,
        )
        self._approve_current_fee(student)

        response = self._enroll(student, self.current_phd_allocation)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(AnnualProgressReport.objects.filter(student=student).exists())

    def test_msc_student_is_not_blocked_by_phd_apr_requirement(self):
        student = self._create_student(
            programme=StudentProfile.Programme.MSC,
            admission_year=2024,
        )
        self._approve_current_fee(student)

        response = self._enroll(student, self.current_msc_allocation)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(AnnualProgressReport.objects.filter(student=student).exists())

    def test_rejected_enrollment_can_be_retried_using_existing_record(self):
        student = self._create_student()
        self._approve_current_fee(student)
        rejected = Enrollment.objects.create(
            student=student,
            allocation=self.current_msc_allocation,
            status=Enrollment.Status.REJECTED,
            rejection_reason="Please correct the application.",
        )

        response = self._enroll(student, self.current_msc_allocation)

        self.assertTrue(status.HTTP_200_OK <= response.status_code < status.HTTP_300_MULTIPLE_CHOICES)
        rejected.refresh_from_db()
        self.assertEqual(response.data["id"], rejected.pk)
        self.assertEqual(rejected.status, Enrollment.Status.PENDING)
        self.assertEqual(rejected.rejection_reason, "")
        self.assertEqual(
            Enrollment.objects.filter(
                student=student, allocation=self.current_msc_allocation
            ).count(),
            1,
        )

    def test_pending_and_approved_enrollments_still_prevent_duplicates(self):
        for existing_status in (Enrollment.Status.PENDING, Enrollment.Status.APPROVED):
            with self.subTest(status=existing_status):
                student = self._create_student()
                self._approve_current_fee(student)
                existing = Enrollment.objects.create(
                    student=student,
                    allocation=self.current_msc_allocation,
                    status=existing_status,
                )

                response = self._enroll(student, self.current_msc_allocation)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                existing.refresh_from_db()
                self.assertEqual(existing.status, existing_status)
                self.assertEqual(
                    Enrollment.objects.filter(
                        student=student, allocation=self.current_msc_allocation
                    ).count(),
                    1,
                )


class CourseMaterialAPITests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name, DEBUG=True)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        original_urlpatterns = project_urls.urlpatterns
        importlib.reload(project_urls)
        clear_url_caches()

        def restore_urlpatterns():
            project_urls.urlpatterns = original_urlpatterns
            clear_url_caches()

        self.addCleanup(restore_urlpatterns)
        self.client = APIClient()
        self.session = AcademicSession.objects.create(
            name="2025/2026", is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 10, 1), end_date=date(2026, 7, 31),
        )
        self.programme = Programme.objects.create(
            name="Computer Science", programme_type="MSC", duration_years=2,
        )
        self.course = Course.objects.create(
            code="CSC803", title="Distributed Systems", credit_units=3,
            semester="FIRST", programme=self.programme,
        )
        user_model = get_user_model()
        lecturer_user = user_model.objects.create_user(
            email="lecturer2@example.com", password="test-password", role="LECTURER",
            first_name="Ada", last_name="Lecturer",
        )
        enrolled_user = user_model.objects.create_user(
            email="enrolled@example.com", password="test-password", role="STUDENT",
            first_name="Enrolled", last_name="Student",
        )
        unenrolled_user = user_model.objects.create_user(
            email="unenrolled@example.com", password="test-password", role="STUDENT",
            first_name="Unenrolled", last_name="Student",
        )
        self.lecturer = LecturerProfile.objects.create(
            user=lecturer_user, staff_id="L010", status="ACTIVE",
        )
        other_lecturer_user = user_model.objects.create_user(
            email="other-lecturer@example.com", password="test-password-123", role="LECTURER",
            first_name="Other", last_name="Lecturer",
        )
        self.other_lecturer = LecturerProfile.objects.create(
            user=other_lecturer_user, staff_id="L011", status="ACTIVE",
        )
        self.enrolled_student = StudentProfile.objects.create(
            user=enrolled_user, programme="MSC", matric_number="M010",
            admission_year=2025, status="ACTIVE",
        )
        self.unenrolled_student = StudentProfile.objects.create(
            user=unenrolled_user, programme="MSC", matric_number="M011",
            admission_year=2025, status="ACTIVE",
        )
        self.allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer, course=self.course, session=self.session,
            semester="FIRST",
        )
        Enrollment.objects.create(
            student=self.enrolled_student, allocation=self.allocation, status="APPROVED",
        )
        self.material = CourseMaterial.objects.create(
            allocation=self.allocation, uploader=self.lecturer, title="Lecture Notes 1",
            file=SimpleUploadedFile("notes.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
        )
        self.other_course = Course.objects.create(
            code="CSC804", title="Other Course", credit_units=3,
            semester=Course.Semester.FIRST, programme=self.programme,
        )
        self.other_allocation = CourseAllocation.objects.create(
            lecturer=self.other_lecturer, course=self.other_course, session=self.session,
            semester=Course.Semester.FIRST,
        )
        self.other_material = CourseMaterial.objects.create(
            allocation=self.other_allocation, uploader=self.other_lecturer,
            title="Other Lecturer Material",
            file=SimpleUploadedFile("other.pdf", b"%PDF-other", content_type="application/pdf"),
        )

    def test_enrolled_student_sees_material_without_fee_payment(self):
        self.assertFalse(FeePayment.objects.filter(student=self.enrolled_student).exists())
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["title"], "Lecture Notes 1")
        self.assertEqual(response.data[0]["course_code"], "CSC803")
        self.assertTrue(response.data[0]["file_available"])
        self.assertFalse(response.data[0]["can_delete"])

    def test_unenrolled_student_cannot_see_material(self):
        self.client.force_authenticate(self.unenrolled_student.user)
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"], "You are not enrolled in this course.")
        self.assertEqual(
            response.json(),
            {
                "success": False,
                "status_code": status.HTTP_403_FORBIDDEN,
                "errors": {"detail": "You are not enrolled in this course."},
            },
        )

    def test_rejected_fee_payment_does_not_block_access(self):
        FeePayment.objects.create(
            student=self.enrolled_student, academic_year=self.session.name,
            amount=1000, payment_method="MANUAL", status="REJECTED",
        )
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_unauthenticated_user_cannot_access_materials(self):
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_enrolled_student_can_download_material(self):
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", response.get("Content-Disposition", "").lower())
        self.assertIn("notes.pdf", response.get("Content-Disposition", ""))
        try:
            self.assertEqual(
                b"".join(response.streaming_content),
                b"%PDF-1.4 test",
            )
        finally:
            response.close()

    def test_anonymous_user_cannot_download_material(self):
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_unenrolled_student_cannot_download_material(self):
        self.client.force_authenticate(self.unenrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_inactive_student_cannot_download_material(self):
        self.enrolled_student.status = StudentProfile.Status.SUSPENDED
        self.enrolled_student.save(update_fields=["status"])
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_student_without_profile_cannot_download_material(self):
        user = get_user_model().objects.create_user(
            email="no-profile@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.client.force_authenticate(user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_student_enrolled_in_another_allocation_cannot_download_material(self):
        Enrollment.objects.create(
            student=self.unenrolled_student,
            allocation=self.other_allocation,
            status=Enrollment.Status.APPROVED,
        )
        self.client.force_authenticate(self.unenrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_assigned_lecturer_can_download_material(self):
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", response.get("Content-Disposition", "").lower())
        self.assertIn("notes.pdf", response.get("Content-Disposition", ""))
        try:
            self.assertEqual(
                b"".join(response.streaming_content),
                b"%PDF-1.4 test",
            )
        finally:
            response.close()

    def test_other_lecturer_cannot_download_material(self):
        self.client.force_authenticate(self.other_lecturer.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_inactive_assigned_lecturer_cannot_download_material(self):
        self.lecturer.status = LecturerProfile.Status.PENDING
        self.lecturer.save(update_fields=["status"])
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_download_material(self):
        admin = get_user_model().objects.create_user(
            email="material-admin@example.com",
            password="test-password",
            role=CustomUser.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", response.get("Content-Disposition", "").lower())
        try:
            self.assertEqual(
                b"".join(response.streaming_content),
                b"%PDF-1.4 test",
            )
        finally:
            response.close()

    def test_nonexistent_material_returns_not_found(self):
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk + 1000000}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_material_without_available_file_returns_not_found(self):
        self.material.file.storage.delete(self.material.file.name)
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(
            f"/api/courses/materials/{self.material.pk}/download/"
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_material_serializer_does_not_expose_raw_media_url(self):
        serialized = CourseMaterialSerializer(self.material).data

        self.assertNotIn(self.material.file.url, str(serialized))

    def test_material_serializer_uses_protected_url_when_stored_file_is_missing(self):
        raw_media_url = self.material.file.url
        self.material.file.storage.delete(self.material.file.name)

        serialized = CourseMaterialSerializer(self.material).data

        self.assertFalse(serialized["file_available"])
        self.assertEqual(
            serialized["file"],
            f"/api/courses/materials/{self.material.pk}/download/",
        )
        self.assertNotIn(raw_media_url, str(serialized))

    def test_raw_media_url_cannot_bypass_material_download(self):
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(self.material.file.url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_lecturer_can_still_upload_material(self):
        self.client.force_authenticate(self.lecturer.user)
        upload = SimpleUploadedFile(
            "slides.pdf", b"%PDF-1.4 more test content", content_type="application/pdf"
        )
        response = self.client.post(
            f"/api/courses/materials/{self.allocation.id}/upload/",
            {"title": "Week 2 Slides", "file": upload},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["title"], "Week 2 Slides")
        material = CourseMaterial.objects.get(allocation=self.allocation, title="Week 2 Slides")
        self.assertEqual(
            response.data["file"],
            f"/api/courses/materials/{material.id}/download/",
        )
        self.assertTrue(material.file.storage.exists(material.file.name))
        with material.file.open("rb") as stored_file:
            self.assertEqual(stored_file.read(), b"%PDF-1.4 more test content")
        retrieved = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(retrieved.status_code, status.HTTP_200_OK)
        returned_material = next(item for item in retrieved.data if item["id"] == material.id)
        self.assertTrue(returned_material["file_available"])
        self.assertEqual(returned_material["file"], response.data["file"])

        download_url = response.data["file"]
        self.client.force_authenticate(self.lecturer.user)
        media_response = self.client.get(download_url)
        self.assertEqual(media_response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", media_response.get("Content-Disposition", "").lower())
        try:
            self.assertEqual(
                b"".join(media_response.streaming_content),
                b"%PDF-1.4 more test content",
            )
        finally:
            media_response.close()

        self.client.force_authenticate(user=None)
        unauthenticated_response = self.client.get(download_url)
        self.assertIn(
            unauthenticated_response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_missing_stored_file_is_reported_without_deleting_material_record(self):
        self.material.file.storage.delete(self.material.file.name)
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertFalse(response.data[0]["can_delete"])
        self.assertFalse(response.data[0]["file_available"])
        self.assertTrue(CourseMaterial.objects.filter(pk=self.material.pk).exists())

    def test_recent_materials_only_includes_allowed_allocations(self):
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.get("/api/courses/materials/recent/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.material.id)
        self.client.force_authenticate(self.unenrolled_student.user)
        response = self.client.get("/api/courses/materials/recent/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    def test_lecturer_can_see_own_allocation_material(self):
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertTrue(response.data[0]["can_delete"])

    def test_lecturer_can_delete_own_material_and_file(self):
        self.client.force_authenticate(self.lecturer.user)
        file_name = self.material.file.name
        file_storage = self.material.file.storage
        response = self.client.delete(
            f"/api/courses/materials/{self.allocation.id}/{self.material.id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(CourseMaterial.objects.filter(pk=self.material.pk).exists())
        self.assertFalse(file_storage.exists(file_name))

    def test_lecturer_cannot_delete_another_lecturers_material(self):
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.delete(
            f"/api/courses/materials/{self.other_allocation.id}/{self.other_material.id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(CourseMaterial.objects.filter(pk=self.other_material.pk).exists())
        self.assertTrue(self.other_material.file.storage.exists(self.other_material.file.name))

    def test_unauthenticated_user_cannot_delete_material(self):
        response = self.client.delete(
            f"/api/courses/materials/{self.allocation.id}/{self.material.id}/"
        )
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        self.assertTrue(CourseMaterial.objects.filter(pk=self.material.pk).exists())

    def test_student_cannot_delete_material(self):
        self.client.force_authenticate(self.enrolled_student.user)
        response = self.client.delete(
            f"/api/courses/materials/{self.allocation.id}/{self.material.id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(CourseMaterial.objects.filter(pk=self.material.pk).exists())

    def test_lecturer_can_delete_material_when_file_is_already_missing(self):
        self.material.file.storage.delete(self.material.file.name)
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.delete(
            f"/api/courses/materials/{self.allocation.id}/{self.material.id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(CourseMaterial.objects.filter(pk=self.material.pk).exists())

    def test_deleted_material_is_absent_from_student_lists_and_dashboard_materials(self):
        self.client.force_authenticate(self.lecturer.user)
        response = self.client.delete(
            f"/api/courses/materials/{self.allocation.id}/{self.material.id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.client.force_authenticate(self.enrolled_student.user)
        listed = self.client.get(f"/api/courses/materials/{self.allocation.id}/")
        recent = self.client.get("/api/courses/materials/recent/")
        self.assertEqual(listed.data, [])
        self.assertEqual(recent.data, [])

    def test_upload_records_authenticated_lecturer_as_uploader(self):
        self.client.force_authenticate(self.lecturer.user)
        upload = SimpleUploadedFile("owned.pdf", b"%PDF-owned", content_type="application/pdf")
        response = self.client.post(
            f"/api/courses/materials/{self.allocation.id}/upload/",
            {"file": upload},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            CourseMaterial.objects.get(pk=response.data["id"]).uploader_id,
            self.lecturer.id,
        )


class AdminAcademicCrudTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email="academic-admin@example.com",
            password="test-password",
            role=CustomUser.Role.ADMIN,
        )
        self.student_user = CustomUser.objects.create_user(
            email="academic-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.lecturer_user = CustomUser.objects.create_user(
            email="academic-lecturer@example.com",
            password="test-password",
            role=CustomUser.Role.LECTURER,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.MSC,
            matric_number="ADUST/PG/TEST/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user,
            staff_id="STAFF-TEST-001",
            status=LecturerProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(user=self.admin)
        self.sessions_url = reverse("courses:admin_session_list")
        self.programmes_url = reverse("courses:admin_programme_list")
        self.courses_url = reverse("courses:admin_course_list")

    def create_session(self, **overrides):
        data = {
            "name": "2026/2027",
            "start_date": "2026-09-01",
            "end_date": "2027-07-31",
            "department_fee": "1000.00",
            "is_current": False,
        }
        data.update(overrides)
        return AcademicSession.objects.create(**data)

    def create_programme(self, **overrides):
        data = {
            "name": "Computer Science",
            "programme_type": Programme.ProgrammeType.MSC,
            "duration_years": 2,
        }
        data.update(overrides)
        return Programme.objects.create(**data)

    def test_admin_can_create_read_update_and_delete_all_academic_records(self):
        session_response = self.client.post(self.sessions_url, {
            "name": "2026/2027",
            "start_date": "2026-09-01",
            "end_date": "2027-07-31",
            "department_fee": "1000.00",
            "is_current": True,
        }, format="json")
        self.assertEqual(session_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(session_response.data["department_fee"], "1000.00")
        session_id = session_response.data["id"]
        self.assertEqual(self.client.get(self.sessions_url).data[0]["name"], "2026/2027")
        self.assertEqual(
            self.client.get(reverse("courses:admin_session_detail", args=[session_id])).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(self.client.patch(
            reverse("courses:admin_session_detail", args=[session_id]),
            {"name": "2026/2028"},
            format="json",
        ).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.delete(
            reverse("courses:admin_session_detail", args=[session_id])
        ).status_code, status.HTTP_204_NO_CONTENT)

        programme_response = self.client.post(self.programmes_url, {
            "name": "Computer Science",
            "programme_type": "MSC",
            "duration_years": 2,
            "description": "Postgraduate computing programme",
        }, format="json")
        self.assertEqual(programme_response.status_code, status.HTTP_201_CREATED)
        programme_id = programme_response.data["id"]
        self.assertEqual(self.client.get(self.programmes_url).data[0]["description"],
                         "Postgraduate computing programme")
        self.assertEqual(self.client.patch(
            reverse("courses:admin_programme_detail", args=[programme_id]),
            {"duration_years": 3},
            format="json",
        ).status_code, status.HTTP_200_OK)

        course_response = self.client.post(self.courses_url, {
            "code": "csc801",
            "title": "Advanced Computing",
            "credit_units": 3,
            "semester": "FIRST",
            "programme": programme_id,
            "is_elective": False,
            "is_active": True,
            "description": "Graduate-level course",
        }, format="json")
        self.assertEqual(course_response.status_code, status.HTTP_201_CREATED)
        course_id = course_response.data["id"]
        self.assertEqual(course_response.data["code"], "CSC801")
        self.assertEqual(course_response.data["programme_name"], "Computer Science")
        self.assertEqual(self.client.get(self.courses_url).data[0]["title"], "Advanced Computing")
        self.assertEqual(self.client.patch(
            reverse("courses:admin_course_detail", args=[course_id]),
            {"title": "Advanced Computing II"},
            format="json",
        ).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.delete(
            reverse("courses:admin_course_detail", args=[course_id])
        ).status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(self.client.delete(
            reverse("courses:admin_programme_detail", args=[programme_id])
        ).status_code, status.HTTP_204_NO_CONTENT)

    def test_students_and_lecturers_cannot_access_any_admin_crud_operation(self):
        session = self.create_session()
        programme = self.create_programme()
        course = Course.objects.create(
            code="CSC801",
            title="Advanced Computing",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=programme,
        )
        routes = (
            (self.sessions_url, reverse("courses:admin_session_detail", args=[session.pk])),
            (self.programmes_url, reverse("courses:admin_programme_detail", args=[programme.pk])),
            (self.courses_url, reverse("courses:admin_course_detail", args=[course.pk])),
        )
        for user in (self.student_user, self.lecturer_user):
            self.client.force_authenticate(user=user)
            for collection_url, detail_url in routes:
                self.assertEqual(self.client.get(collection_url).status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(self.client.post(collection_url, {}, format="json").status_code,
                                 status.HTTP_403_FORBIDDEN)
                self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(self.client.patch(detail_url, {}, format="json").status_code,
                                 status.HTTP_403_FORBIDDEN)
                self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

    def test_invalid_required_duplicate_and_non_positive_inputs_are_rejected(self):
        self.assertEqual(self.client.post(self.sessions_url, {}, format="json").status_code,
                         status.HTTP_400_BAD_REQUEST)
        missing_fee = self.client.post(self.sessions_url, {
            "name": "2026/2027",
            "start_date": "2026-09-01",
            "end_date": "2027-07-31",
        }, format="json")
        self.assertEqual(missing_fee.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("department_fee", missing_fee.data["errors"])
        missing_fee_error = missing_fee.json()
        self.assertEqual(missing_fee_error["success"], False)
        self.assertEqual(
            missing_fee_error["status_code"],
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn("department_fee", missing_fee_error["errors"])
        self.assertEqual(missing_fee_error["errors"], missing_fee.data["errors"])

        for invalid_fee in ("not-a-number", "-1.00", "1.001"):
            invalid_fee_response = self.client.post(self.sessions_url, {
                "name": "2026/2027",
                "start_date": "2026-09-01",
                "end_date": "2027-07-31",
                "department_fee": invalid_fee,
            }, format="json")
            self.assertEqual(invalid_fee_response.status_code, status.HTTP_400_BAD_REQUEST)

        invalid_dates = self.client.post(self.sessions_url, {
            "name": "2026/2027",
            "start_date": "2027-01-01",
            "end_date": "2026-12-31",
            "department_fee": "1000.00",
        }, format="json")
        self.assertEqual(invalid_dates.status_code, status.HTTP_400_BAD_REQUEST)
        self.create_session()
        duplicate_session = self.client.post(self.sessions_url, {
            "name": "2026/2027",
            "start_date": "2026-09-01",
            "end_date": "2027-07-31",
            "department_fee": "1000.00",
        }, format="json")
        self.assertEqual(duplicate_session.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("name", duplicate_session.data["errors"])

    def test_concurrent_duplicate_session_name_integrity_error_is_validation_response(self):
        from django.db import IntegrityError
        from unittest.mock import patch

        for error_message in (
            "UNIQUE constraint failed: courses_academicsession.name",
            "UNIQUE constraint failed: index 'unique_academic_session_name_ci'",
        ):
            with self.subTest(error_message=error_message), patch(
                "courses.views.AcademicSessionSerializer.save",
                side_effect=IntegrityError(error_message),
            ):
                response = self.client.post(self.sessions_url, {
                    "name": "2026/2027",
                    "start_date": "2026-09-01",
                    "end_date": "2027-07-31",
                    "department_fee": "1000.00",
                }, format="json")

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("name", response.data["errors"])

        self.assertEqual(self.client.post(self.programmes_url, {
            "name": "Invalid Duration",
            "programme_type": "MSC",
            "duration_years": 0,
        }, format="json").status_code, status.HTTP_400_BAD_REQUEST)
        self.create_programme()
        duplicate_programme = self.client.post(self.programmes_url, {
            "name": "computer science",
            "programme_type": "MSC",
            "duration_years": 2,
        }, format="json")
        self.assertEqual(duplicate_programme.status_code, status.HTTP_400_BAD_REQUEST)

        programme = Programme.objects.get(name="Computer Science")
        invalid_course = self.client.post(self.courses_url, {
            "code": "CSC801",
            "title": "Advanced Computing",
            "credit_units": 0,
            "semester": "FIRST",
            "programme": programme.pk,
        }, format="json")
        self.assertEqual(invalid_course.status_code, status.HTTP_400_BAD_REQUEST)
        Course.objects.create(
            code="CSC801",
            title="Advanced Computing",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=programme,
        )
        duplicate_course = self.client.post(self.courses_url, {
            "code": "csc801",
            "title": "Different title",
            "credit_units": 3,
            "semester": "FIRST",
            "programme": programme.pk,
        }, format="json")
        self.assertEqual(duplicate_course.status_code, status.HTTP_400_BAD_REQUEST)

    def test_referenced_records_cannot_be_deleted_or_cascade_academic_history(self):
        session = self.create_session(is_current=True)
        programme = self.create_programme()
        course = Course.objects.create(
            code="CSC801",
            title="Advanced Computing",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=programme,
        )
        allocation = CourseAllocation.objects.create(
            lecturer=self.lecturer,
            course=course,
            session=session,
            semester=Course.Semester.FIRST,
        )
        enrollment = Enrollment.objects.create(
            student=self.student,
            allocation=allocation,
            status=Enrollment.Status.APPROVED,
        )
        result_batch = SemesterResultBatch.objects.create(
            session=session,
            semester=Course.Semester.FIRST,
            programme_type=Programme.ProgrammeType.MSC,
        )

        session_delete = self.client.delete(reverse("courses:admin_session_detail", args=[session.pk]))
        self.assertEqual(session_delete.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("referenced", session_delete.data["detail"])
        self.assertTrue(AcademicSession.objects.filter(pk=session.pk).exists())
        self.assertTrue(SemesterResultBatch.objects.filter(pk=result_batch.pk).exists())
        self.assertTrue(Enrollment.objects.filter(pk=enrollment.pk).exists())

        FeePayment.objects.create(
            student=self.student,
            academic_year=session.name,
            amount="100.00",
            payment_method=FeePayment.PaymentMethod.MANUAL,
        )
        rename_response = self.client.patch(
            reverse("courses:admin_session_detail", args=[session.pk]),
            {"name": "2026/2028"},
            format="json",
        )
        self.assertEqual(rename_response.status_code, status.HTTP_200_OK)
        self.assertTrue(FeePayment.objects.filter(academic_year="2026/2028").exists())
        session_delete = self.client.delete(reverse("courses:admin_session_detail", args=[session.pk]))
        self.assertEqual(session_delete.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("fee payments", session_delete.data["detail"])

        programme_delete = self.client.delete(reverse("courses:admin_programme_detail", args=[programme.pk]))
        self.assertEqual(programme_delete.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(Programme.objects.filter(pk=programme.pk).exists())
        self.assertTrue(Course.objects.filter(pk=course.pk).exists())

        course_delete = self.client.delete(reverse("courses:admin_course_detail", args=[course.pk]))
        self.assertEqual(course_delete.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(Course.objects.filter(pk=course.pk).exists())
        self.assertTrue(CourseAllocation.objects.filter(pk=allocation.pk).exists())


class EnrollmentDropWithResultTests(APITestCase):
    def setUp(self):
        user = CustomUser.objects.create_user(
            email="drop-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
            first_name="Drop",
            last_name="Student",
        )
        self.student = StudentProfile.objects.create(
            user=user,
            programme=StudentProfile.Programme.MSC,
            matric_number="DROP-001",
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        lecturer_user = CustomUser.objects.create_user(
            email="drop-lecturer@example.com",
            password="test-password",
            role=CustomUser.Role.LECTURER,
            first_name="Drop",
            last_name="Lecturer",
        )
        lecturer = LecturerProfile.objects.create(
            user=lecturer_user,
            staff_id="DROP-L-001",
            status=LecturerProfile.Status.ACTIVE,
        )
        session = AcademicSession.objects.create(
            name="2025/2026",
            is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 7, 31),
        )
        programme = Programme.objects.create(
            name="Drop Test Programme",
            programme_type=Programme.ProgrammeType.MSC,
            duration_years=2,
        )
        course = Course.objects.create(
            code="DROP801",
            title="Protected Result Course",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=programme,
        )
        allocation = CourseAllocation.objects.create(
            lecturer=lecturer,
            course=course,
            session=session,
            semester=Course.Semester.FIRST,
        )
        self.enrollment = Enrollment.objects.create(
            student=self.student,
            allocation=allocation,
            status=Enrollment.Status.APPROVED,
        )
        batch = SemesterResultBatch.objects.create(
            session=session,
            semester=Course.Semester.FIRST,
            programme_type=Programme.ProgrammeType.MSC,
        )
        self.result = Result.objects.create(
            enrollment=self.enrollment,
            batch=batch,
            score=85,
        )
        self.client.force_authenticate(user)
        self.client.raise_request_exception = False

    def test_enrollment_with_result_returns_conflict_and_remains_intact(self):
        response = self.client.delete(
            reverse(
                "courses:enrollment_drop",
                kwargs={"pk": self.enrollment.pk},
            )
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            response.data,
            {"detail": "This course already has a result and can't be dropped."},
        )
        self.assertTrue(Enrollment.objects.filter(pk=self.enrollment.pk).exists())
        self.assertTrue(Result.objects.filter(pk=self.result.pk).exists())


class AdminEnrollmentApprovalTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email="enrollment-admin@example.com",
            password="test-password",
            role=CustomUser.Role.ADMIN,
        )
        self.student_user = CustomUser.objects.create_user(
            email="enrollment-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.MSC,
            matric_number="ENR/TEST/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )
        lecturer_user = CustomUser.objects.create_user(
            email="enrollment-lecturer@example.com",
            password="test-password",
            role=CustomUser.Role.LECTURER,
        )
        lecturer = LecturerProfile.objects.create(
            user=lecturer_user,
            staff_id="ENR-TEST-001",
            status=LecturerProfile.Status.ACTIVE,
        )
        session = AcademicSession.objects.create(
            name="2026/2027",
            department_fee="1000.00",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 7, 31),
        )
        programme = Programme.objects.create(
            name="Enrollment Test Programme",
            programme_type=Programme.ProgrammeType.MSC,
            duration_years=2,
        )
        course = Course.objects.create(
            code="ENR801",
            title="Enrollment Test Course",
            credit_units=3,
            semester=Course.Semester.FIRST,
            programme=programme,
        )
        allocation = CourseAllocation.objects.create(
            lecturer=lecturer,
            course=course,
            session=session,
            semester=Course.Semester.FIRST,
        )
        self.enrollment = Enrollment.objects.create(student=student, allocation=allocation)
        self.client.force_authenticate(user=self.admin)
        self.url = reverse("courses:admin_approve_enrollment", args=[self.enrollment.pk])

    def post_action(self, action):
        return self.client.post(self.url, {"action": action}, format="json")

    def notification_count(self):
        return Notification.objects.filter(recipient=self.student_user).count()

    def test_pending_enrollment_approval_sends_one_notification_and_cannot_repeat(self):
        response = self.post_action("approve")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, Enrollment.Status.APPROVED)
        self.assertEqual(self.notification_count(), 1)

        repeated_response = self.post_action("approve")

        self.assertEqual(repeated_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, Enrollment.Status.APPROVED)
        self.assertEqual(self.notification_count(), 1)

    def test_pending_enrollment_rejection_sends_one_notification(self):
        response = self.post_action("reject")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, Enrollment.Status.REJECTED)
        self.assertEqual(self.notification_count(), 1)

    def test_rejected_enrollment_cannot_be_approved_or_notified(self):
        self.enrollment.status = Enrollment.Status.REJECTED
        self.enrollment.save()

        response = self.post_action("approve")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, Enrollment.Status.REJECTED)
        self.assertEqual(self.notification_count(), 0)

    def test_approved_enrollment_cannot_be_rejected_or_notified_again(self):
        self.enrollment.status = Enrollment.Status.APPROVED
        self.enrollment.save()

        response = self.post_action("reject")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, Enrollment.Status.APPROVED)
        self.assertEqual(self.notification_count(), 0)

class CourseAllocationValidationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.session = AcademicSession.objects.create(
            name="2025/2026",
            is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 10, 1),
            end_date=date(2026, 7, 31),
        )
        self.programme = Programme.objects.create(
            name="Computer Science",
            programme_type="MSC",
            duration_years=2,
        )
        self.course = Course.objects.create(
            code="VAL701",
            title="Validation Course",
            credit_units=3,
            semester="FIRST",
            programme=self.programme,
        )
        self.admin = CustomUser.objects.create_user(
            email="allocation-admin@example.com",
            password="test-password",
            role="ADMIN",
        )
        self.lecturer_user = CustomUser.objects.create_user(
            email="allocation-lecturer@example.com",
            password="test-password",
            role="LECTURER",
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user,
            staff_id="VAL-L001",
            status=LecturerProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(self.admin)

    def _allocate(self, lecturer=None, semester="FIRST"):
        return self.client.post(
            "/api/courses/admin/allocate/",
            {
                "course": self.course.pk,
                "lecturer": (lecturer or self.lecturer).pk,
                "session": self.session.pk,
                "semester": semester,
            },
            format="json",
        )

    def test_allocation_rejects_semester_different_from_course(self):
        response = self._allocate(semester="SECOND")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            CourseAllocation.objects.filter(course=self.course).exists()
        )

    def test_allocation_rejects_inactive_lecturer(self):
        inactive_user = CustomUser.objects.create_user(
            email="inactive-lecturer@example.com",
            password="test-password",
            role="LECTURER",
        )
        inactive_lecturer = LecturerProfile.objects.create(
            user=inactive_user,
            staff_id="VAL-L002",
            status=LecturerProfile.Status.PENDING,
        )
        response = self._allocate(lecturer=inactive_lecturer)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            CourseAllocation.objects.filter(course=self.course).exists()
        )

    def test_allocation_accepts_active_lecturer_with_matching_semester(self):
        response = self._allocate()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            CourseAllocation.objects.filter(
                course=self.course,
                lecturer=self.lecturer,
                semester="FIRST",
            ).exists()
        )
