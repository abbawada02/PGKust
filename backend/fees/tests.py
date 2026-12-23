import tempfile
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import StudentProfile
from courses.models import AcademicSession
from .models import FeePayment


class FeeCrashFixTests(APITestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_override = override_settings(
            MEDIA_ROOT=self.media_directory.name
        )
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

        user_model = get_user_model()
        self.student_user = user_model.objects.create_user(
            email="student-fees@example.com",
            password="test-password",
            role="STUDENT",
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme="MSC",
            matric_number="MSC-FEE-1",
            admission_year=2025,
            status="ACTIVE",
        )

        self.session = AcademicSession.objects.create(
            name="2025/2026",
            is_current=True,
            department_fee="1000.00",
            start_date=date(2025, 10, 1),
            end_date=date(2026, 7, 31),
        )

        self.client.force_authenticate(self.student_user)

    def test_rejected_manual_payment_can_be_resubmitted(self):
        fee = FeePayment.objects.create(
            student=self.student,
            academic_year=self.session.name,
            amount="1000.00",
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.REJECTED,
            rejection_reason="Receipt was unclear.",
        )

        receipt = SimpleUploadedFile(
            "new-receipt.pdf",
            b"New payment receipt",
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("fees:pay_manual"),
            {"amount": "1500.00", "receipt": receipt},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        fee.refresh_from_db()
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)
        self.assertEqual(fee.pk, response.data["id"])
        self.assertEqual(fee.status, FeePayment.Status.PENDING)
        self.assertEqual(fee.amount, 1500)
        self.assertEqual(fee.rejection_reason, "")
        self.assertIsNone(fee.approved_at)
        self.assertIsNone(fee.approved_by)
        self.assertTrue(fee.receipt_file)

    def test_fee_endpoints_reject_requests_without_active_session(self):
        self.session.is_current = False
        self.session.save()

        endpoints = [
            ("fees:fee_status", "get"),
            ("fees:pay_manual", "post"),
            ("fees:pay_online_init", "post"),
        ]

        for url_name, method in endpoints:
            with self.subTest(endpoint=url_name):
                url = reverse(url_name)

                if method == "get":
                    response = self.client.get(url)
                else:
                    response = self.client.post(url, {"amount": "1000"})

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                self.assertEqual(
                    response.data["detail"],
                    "No active academic session",
                )
