
import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import StudentProfile
from courses.models import AcademicSession
from fees.models import FeePayment


User = get_user_model()


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class DepartmentFeePaymentTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            email="fee-test@example.com",
            password="TestPassword123!",
            role=User.Role.STUDENT,
        )

        self.student = StudentProfile.objects.create(
            user=self.user,
            programme=StudentProfile.Programme.MSC,
            matric_number="FEE/TEST/001",
            admission_year=2026,
            status=StudentProfile.Status.ACTIVE,
        )

        self.session = AcademicSession.objects.create(
            name="2026/2027",
            is_current=True,
            department_fee=Decimal("1250.75"),
            start_date="2026-09-01",
            end_date="2027-07-31",
        )

        self.client.force_authenticate(user=self.user)

    def make_receipt(self):
        return SimpleUploadedFile(
            "receipt.pdf",
            b"Test receipt content",
            content_type="application/pdf",
        )

    def test_manual_payment_uses_official_fee_not_client_amount(self):
        response = self.client.post(
            "/api/fees/pay/manual/",
            {
                "amount": "1",
                "receipt": self.make_receipt(),
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)

        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, Decimal("1250.75"))

    def test_manual_payment_ignores_nonnumeric_client_amount(self):
        response = self.client.post(
            "/api/fees/pay/manual/",
            {
                "amount": "not-a-number",
                "receipt": self.make_receipt(),
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)

        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, Decimal("1250.75"))

    @patch("requests.post")
    def test_online_payment_uses_official_fee_not_client_amount(self, mock_post):
        mock_post.return_value.json.return_value = {
            "status": True,
            "data": {
                "reference": "TEST-REF-001",
                "authorization_url": "https://checkout.paystack.com/test",
            },
        }

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {"amount": "1"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["amount"], 125075)

        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, Decimal("1250.75"))

    @patch("requests.post")
    def test_online_payment_ignores_nonnumeric_client_amount(self, mock_post):
        mock_post.return_value.json.return_value = {
            "status": True,
            "data": {
                "reference": "TEST-REF-002",
                "authorization_url": "https://checkout.paystack.com/test",
            },
        }

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {"amount": "not-a-number"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["amount"], 125075)

        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, Decimal("1250.75"))

    def test_manual_payment_requires_current_academic_session(self):
        self.session.delete()

        response = self.client.post(
            "/api/fees/pay/manual/",
            {"receipt": self.make_receipt()},
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(FeePayment.objects.exists())

    @patch("requests.post")
    def test_online_payment_requires_current_academic_session(self, mock_post):
        self.session.delete()

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {"amount": "1"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(mock_post.called)
        self.assertFalse(FeePayment.objects.exists())
