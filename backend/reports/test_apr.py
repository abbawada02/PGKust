from datetime import date
from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APITestCase, APIClient

from accounts.models import (
    AdminProfile,
    CustomUser,
    LecturerProfile,
    StudentProfile,
)
from courses.models import AcademicSession
from reports.models import AnnualProgressReport


class APRWorkflowTests(APITestCase):
    def setUp(self):
        self.client = APIClient()

        self.session = AcademicSession.objects.create(
            name="2026/2027",
            is_current=True,
            department_fee="50000.00",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 7, 31),
        )

        self.student_user = self.make_user(
            "student@example.com", CustomUser.Role.STUDENT
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD/2026/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )

        self.lecturer_user = self.make_user(
            "lecturer@example.com", CustomUser.Role.LECTURER
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user,
            staff_id="LEC001",
            specialization="Computer Science",
            is_supervisor=True,
            status=LecturerProfile.Status.ACTIVE,
        )
        self.student.supervisor = self.lecturer
        self.student.save()

        self.coordinator_user = self.make_user(
            "coordinator@example.com", CustomUser.Role.ADMIN
        )
        self.coordinator = AdminProfile.objects.create(
            user=self.coordinator_user,
            admin_role=AdminProfile.AdminRole.PG_COORDINATOR,
        )

        self.hod_user = self.make_user(
            "hod@example.com", CustomUser.Role.ADMIN
        )
        self.hod = AdminProfile.objects.create(
            user=self.hod_user,
            admin_role=AdminProfile.AdminRole.HOD,
        )

        self.msc_user = self.make_user(
            "msc@example.com", CustomUser.Role.STUDENT
        )
        self.msc_student = StudentProfile.objects.create(
            user=self.msc_user,
            programme=StudentProfile.Programme.MSC,
            matric_number="MSC/2026/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )

        self.other_student_user = self.make_user(
            "other@example.com", CustomUser.Role.STUDENT
        )
        self.other_student = StudentProfile.objects.create(
            user=self.other_student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD/2026/002",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )

    @staticmethod
    def make_user(email, role):
        return CustomUser.objects.create_user(
            email=email,
            password="test-password",
            role=role,
            first_name="Test",
            last_name="User",
        )

    def create_apr(self, student=None, status=AnnualProgressReport.Status.DRAFT):
        return AnnualProgressReport.objects.create(
            student=student or self.student,
            session=self.session,
            year_of_study=1,
            research_progress="Completed initial literature review.",
            training_activities="Attended research methodology workshop.",
            publications="",
            issues_concerns="",
            next_year_plan="Complete the research proposal.",
            status=status,
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def test_phd_student_can_create_apr(self):
        self.authenticate(self.student_user)

        response = self.client.post(
            "/api/reports/apr/create/",
            {
                "year_of_study": 1,
                "research_progress": "Literature review completed.",
                "training_activities": "Research workshop.",
                "next_year_plan": "Prepare proposal.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "DRAFT")
        self.assertEqual(response.data["student"], self.student.id)
        self.assertTrue(
            AnnualProgressReport.objects.filter(
                student=self.student, session=self.session
            ).exists()
        )

    def test_msc_student_cannot_create_apr(self):
        self.authenticate(self.msc_user)

        response = self.client.post(
            "/api/reports/apr/create/",
            {
                "year_of_study": 1,
                "research_progress": "Progress.",
                "training_activities": "Training.",
                "next_year_plan": "Plan.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_inactive_phd_student_cannot_create_apr(self):
        self.student.status = StudentProfile.Status.SUSPENDED
        self.student.save()
        self.authenticate(self.student_user)

        response = self.client.post("/api/reports/apr/create/", {}, format="json")

        self.assertEqual(response.status_code, 403)

    def test_create_apr_fails_without_current_session(self):
        self.session.is_current = False
        self.session.save()
        self.authenticate(self.student_user)

        response = self.client.post(
            "/api/reports/apr/create/",
            {
                "year_of_study": 1,
                "research_progress": "Progress.",
                "training_activities": "Training.",
                "next_year_plan": "Plan.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_student_cannot_create_duplicate_apr_for_session(self):
        self.create_apr()
        self.authenticate(self.student_user)

        response = self.client.post(
            "/api/reports/apr/create/",
            {
                "year_of_study": 1,
                "research_progress": "Progress.",
                "training_activities": "Training.",
                "next_year_plan": "Plan.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_student_list_contains_only_own_aprs(self):
        self.create_apr()
        self.create_apr(student=self.other_student)
        self.authenticate(self.student_user)

        response = self.client.get("/api/reports/apr/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["student"], self.student.id)

    def test_supervisor_list_contains_supervised_students_aprs(self):
        self.create_apr()
        self.create_apr(student=self.other_student)
        self.authenticate(self.lecturer_user)

        response = self.client.get("/api/reports/apr/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["student"], self.student.id)

    def test_coordinator_can_list_all_aprs(self):
        self.create_apr()
        self.create_apr(student=self.other_student)
        self.authenticate(self.coordinator_user)

        response = self.client.get("/api/reports/apr/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)

    def test_coordinator_can_filter_aprs_by_status(self):
        self.create_apr()
        self.create_apr(
            student=self.other_student,
            status=AnnualProgressReport.Status.SUBMITTED,
        )
        self.authenticate(self.coordinator_user)

        response = self.client.get(
            "/api/reports/apr/?status=SUBMITTED"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["status"], "SUBMITTED")

    def test_student_can_view_own_apr(self):
        apr = self.create_apr()
        self.authenticate(self.student_user)

        response = self.client.get(f"/api/reports/apr/{apr.id}/")

        self.assertEqual(response.status_code, 200)

    def test_student_cannot_view_another_students_apr(self):
        apr = self.create_apr(student=self.other_student)
        self.authenticate(self.student_user)

        response = self.client.get(f"/api/reports/apr/{apr.id}/")

        self.assertEqual(response.status_code, 403)

    def test_assigned_supervisor_can_view_student_apr(self):
        apr = self.create_apr()
        self.authenticate(self.lecturer_user)

        response = self.client.get(f"/api/reports/apr/{apr.id}/")

        self.assertEqual(response.status_code, 200)

    def test_unassigned_lecturer_cannot_view_student_apr(self):
        apr = self.create_apr(student=self.other_student)
        self.authenticate(self.lecturer_user)

        response = self.client.get(f"/api/reports/apr/{apr.id}/")

        self.assertEqual(response.status_code, 403)

    def test_student_can_edit_own_draft(self):
        apr = self.create_apr()
        self.authenticate(self.student_user)

        response = self.client.patch(
            f"/api/reports/apr/{apr.id}/",
            {"research_progress": "Updated research progress."},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        apr.refresh_from_db()
        self.assertEqual(
            apr.research_progress, "Updated research progress."
        )

    def test_student_cannot_edit_non_draft_apr(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUBMITTED
        )
        self.authenticate(self.student_user)

        response = self.client.patch(
            f"/api/reports/apr/{apr.id}/",
            {"research_progress": "Attempted change."},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_student_cannot_edit_another_students_apr(self):
        apr = self.create_apr(student=self.other_student)
        self.authenticate(self.student_user)

        response = self.client.patch(
            f"/api/reports/apr/{apr.id}/",
            {"research_progress": "Unauthorized change."},
            format="json",
        )

        self.assertEqual(response.status_code, 404)

    @patch("reports.views.notify")
    def test_student_can_submit_draft_apr(self, mock_notify):
        apr = self.create_apr()
        self.authenticate(self.student_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/submit/"
        )

        self.assertEqual(response.status_code, 200)
        apr.refresh_from_db()
        self.assertEqual(apr.status, AnnualProgressReport.Status.SUBMITTED)
        self.assertIsNotNone(apr.submitted_at)
        mock_notify.assert_called_once()

    def test_student_cannot_submit_apr_twice(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUBMITTED
        )
        self.authenticate(self.student_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/submit/"
        )

        self.assertEqual(response.status_code, 400)

    def test_student_cannot_submit_another_students_apr(self):
        apr = self.create_apr(student=self.other_student)
        self.authenticate(self.student_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/submit/"
        )

        self.assertEqual(response.status_code, 404)

    def test_lecturer_can_endorse_assigned_submitted_apr(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUBMITTED
        )
        self.authenticate(self.lecturer_user)

        with patch("reports.views.notify") as mock_notify:
            response = self.client.post(
                f"/api/reports/apr/{apr.id}/endorse/",
                {"comments": "Good progress."},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        apr.refresh_from_db()
        self.assertEqual(
            apr.status, AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        )
        self.assertEqual(apr.supervisor_comments, "Good progress.")
        self.assertIsNotNone(apr.supervisor_endorsed_at)
        mock_notify.assert_called_once()

    def test_lecturer_cannot_endorse_unsubmitted_apr(self):
        apr = self.create_apr()
        self.authenticate(self.lecturer_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/endorse/"
        )

        self.assertEqual(response.status_code, 400)

    def test_unassigned_lecturer_cannot_endorse_apr(self):
        apr = self.create_apr(student=self.other_student)
        apr.status = AnnualProgressReport.Status.SUBMITTED
        apr.save()
        self.authenticate(self.lecturer_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/endorse/"
        )

        self.assertEqual(response.status_code, 404)

    def test_inactive_lecturer_cannot_endorse_apr(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUBMITTED
        )
        self.lecturer.status = LecturerProfile.Status.PENDING
        self.lecturer.save()
        self.authenticate(self.lecturer_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/endorse/"
        )

        self.assertEqual(response.status_code, 403)

    @patch("reports.views.notify")
    def test_coordinator_can_approve_endorsed_apr(self, mock_notify):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        )
        self.authenticate(self.coordinator_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/approve/",
            {"action": "approve", "comments": "Approved."},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        apr.refresh_from_db()
        self.assertEqual(
            apr.status, AnnualProgressReport.Status.COORDINATOR_APPROVED
        )
        self.assertTrue(apr.progression_cleared)
        self.assertEqual(apr.coordinator, self.coordinator)
        self.assertEqual(apr.coordinator_comments, "Approved.")
        self.assertIsNotNone(apr.coordinator_approved_at)
        self.assertEqual(mock_notify.call_count, 2)

    @patch("reports.views.notify")
    def test_coordinator_can_reject_endorsed_apr(self, mock_notify):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        )
        self.authenticate(self.coordinator_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/approve/",
            {"action": "reject", "comments": "Please revise the report."},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        apr.refresh_from_db()
        self.assertEqual(apr.status, AnnualProgressReport.Status.REJECTED)
        self.assertFalse(apr.progression_cleared)
        self.assertEqual(
            apr.coordinator_comments, "Please revise the report."
        )
        mock_notify.assert_called_once()

    def test_hod_cannot_approve_apr(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        )
        self.authenticate(self.hod_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/approve/",
            {"action": "approve"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_coordinator_cannot_approve_before_supervisor_endorsement(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUBMITTED
        )
        self.authenticate(self.coordinator_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/approve/",
            {"action": "approve"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_coordinator_cannot_use_invalid_action(self):
        apr = self.create_apr(
            status=AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        )
        self.authenticate(self.coordinator_user)

        response = self.client.post(
            f"/api/reports/apr/{apr.id}/approve/",
            {"action": "something-else"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_missing_apr_returns_404(self):
        self.authenticate(self.student_user)

        response = self.client.get("/api/reports/apr/999999/")

        self.assertEqual(response.status_code, 404)
