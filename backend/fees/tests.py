import tempfile
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import CustomUser, StudentProfile
from courses.models import AcademicSession
from notifications.models import Notification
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


class AdminFeeApprovalTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email="fee-admin@example.com",
            password="test-password",
            role=CustomUser.Role.ADMIN,
        )
        self.student_user = CustomUser.objects.create_user(
            email="fee-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.MSC,
            matric_number="FEE/TEST/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )
        self.fee = FeePayment.objects.create(
            student=self.student,
            academic_year="2026/2027",
            amount="1000.00",
            payment_method=FeePayment.PaymentMethod.MANUAL,
        )
        self.client.force_authenticate(user=self.admin)
        self.url = reverse("fees:admin_approve_fee", args=[self.fee.pk])

    def post_action(self, action, **data):
        return self.client.post(self.url, {"action": action, **data}, format="json")

    def notification_count(self):
        return Notification.objects.filter(recipient=self.student_user).count()

    def test_pending_fee_approval_sends_one_notification_and_cannot_repeat(self):
        response = self.post_action("approve")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, FeePayment.Status.APPROVED)
        self.assertIsNotNone(self.fee.approved_at)
        self.assertEqual(self.notification_count(), 1)

        repeated_response = self.post_action("approve")

        self.assertEqual(repeated_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, FeePayment.Status.APPROVED)
        self.assertEqual(self.notification_count(), 1)

    def test_pending_fee_rejection_sends_one_notification(self):
        response = self.post_action("reject", reason="Receipt is unclear")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, FeePayment.Status.REJECTED)
        self.assertEqual(self.fee.rejection_reason, "Receipt is unclear")
        self.assertEqual(self.notification_count(), 1)

    def test_rejected_fee_cannot_be_approved_or_notified(self):
        self.fee.status = FeePayment.Status.REJECTED
        self.fee.rejection_reason = "Previously rejected"
        self.fee.save()

        response = self.post_action("approve")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, FeePayment.Status.REJECTED)
        self.assertEqual(self.fee.rejection_reason, "Previously rejected")
        self.assertEqual(self.notification_count(), 0)

    def test_approved_fee_cannot_be_rejected_or_notified_again(self):
        self.fee.status = FeePayment.Status.APPROVED
        self.fee.save()

        response = self.post_action("reject", reason="Should not apply")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, FeePayment.Status.APPROVED)
        self.assertEqual(self.fee.rejection_reason, "")
        self.assertEqual(self.notification_count(), 0)
