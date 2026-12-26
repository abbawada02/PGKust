from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import AdminProfile, CustomUser, LecturerProfile, StudentProfile
from courses.models import AcademicSession
from .models import AnnualProgressReport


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
