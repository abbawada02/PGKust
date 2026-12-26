from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import AdminProfile, CustomUser, LecturerProfile, StudentProfile
from courses.models import AcademicSession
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
        self.detail_url = reverse('reports:apr_detail', kwargs={'pk': self.apr.pk})
        self.submit_url = reverse('reports:apr_submit', kwargs={'pk': self.apr.pk})
        self.endorse_url = reverse('reports:apr_endorse', kwargs={'pk': self.apr.pk})
        self.approve_url = reverse('reports:apr_approve', kwargs={'pk': self.apr.pk})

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
        edit_response = self.client.patch(
            self.detail_url,
            {'year_of_study': 2, 'research_progress': 'Updated draft.'},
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
        self.assertEqual(
            approve_response.status_code,
            status.HTTP_200_OK,
            approve_response.data,
        )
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

@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class APRCreateSessionEligibilityTests(APITestCase):
    def setUp(self):
        self.previous_session = AcademicSession.objects.create(
            name='2024/2025',
            department_fee='1000.00',
            start_date='2024-09-01',
            end_date='2025-07-31',
            is_current=False,
        )
        self.current_session = AcademicSession.objects.create(
            name='2025/2026',
            department_fee='1000.00',
            start_date='2025-09-01',
            end_date='2026-07-31',
            is_current=True,
        )
        self.lecturer_user = CustomUser.objects.create_user(
            email='i19-supervisor@example.com',
            password='test-password',
            first_name='Amina',
            last_name='Supervisor',
            role=CustomUser.Role.LECTURER,
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user,
            staff_id='I19-SUP-001',
            status=LecturerProfile.Status.ACTIVE,
        )
        self.student_user = CustomUser.objects.create_user(
            email='i19-student@example.com',
            password='test-password',
            first_name='Bala',
            last_name='Student',
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number='I19-PHD-001',
            admission_year=2024,
            status=StudentProfile.Status.ACTIVE,
            supervisor=self.lecturer,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.student_user)
        self.create_url = reverse('reports:apr_create')

    def _create_apr(self, session, year_of_study=None):
        data = {
            'session': session.pk,
            'research_progress': 'Research progress for this session.',
            'training_activities': 'Research seminar.',
            'publications': '',
            'issues_concerns': '',
            'next_year_plan': 'Continue research.',
        }
        if year_of_study is not None:
            data['year_of_study'] = year_of_study

        return self.client.post(self.create_url, data, format='json')

    def test_student_can_create_apr_for_current_session(self):
        response = self._create_apr(self.current_session, 2)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['session'], self.current_session.pk)
        self.assertEqual(response.data['year_of_study'], 2)

    def test_student_can_create_apr_for_previous_session(self):
        response = self._create_apr(self.previous_session, 1)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['session'], self.previous_session.pk)
        self.assertEqual(response.data['year_of_study'], 1)

    def test_student_cannot_create_apr_for_an_older_session(self):
        older_session = AcademicSession.objects.create(
            name='2023/2024',
            department_fee='1000.00',
            start_date='2023-09-01',
            end_date='2024-07-31',
            is_current=False,
        )

        response = self._create_apr(older_session, 0)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_student_cannot_submit_incorrect_year_of_study(self):
        response = self._create_apr(self.current_session, 1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            AnnualProgressReport.objects.filter(
                student=self.student,
                session=self.current_session,
            ).exists()
        )

    def test_previous_session_before_admission_year_is_rejected(self):
        self.student.admission_year = 2025
        self.student.save(update_fields=['admission_year'])

        response = self._create_apr(self.previous_session, 1)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            AnnualProgressReport.objects.filter(
                student=self.student,
                session=self.previous_session,
            ).exists()
        )

    def test_omitting_session_defaults_to_current_session(self):
        response = self.client.post(
            self.create_url,
            {
                'research_progress': 'Research progress.',
                'training_activities': 'Research seminar.',
                'next_year_plan': 'Continue research.',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['session'], self.current_session.pk)
        self.assertEqual(response.data['year_of_study'], 2)

    def test_student_cannot_submit_malformed_session_id(self):
        response = self.client.post(
            self.create_url,
            {
                'session': 'abc',
                'research_progress': 'Research progress.',
                'training_activities': 'Research seminar.',
                'next_year_plan': 'Continue research.',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_student_cannot_submit_fractional_session_id(self):
        response = self.client.post(
            self.create_url,
            {
                'session': self.current_session.pk + 0.5,
                'research_progress': 'Research progress.',
                'training_activities': 'Research seminar.',
                'next_year_plan': 'Continue research.',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_student_cannot_submit_fractional_year_of_study(self):
        response = self._create_apr(self.current_session, 2.5)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            AnnualProgressReport.objects.filter(
                student=self.student,
                session=self.current_session,
            ).exists()
        )
