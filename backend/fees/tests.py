import hashlib
import hmac
import json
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

    def create_existing_payment(self, method, payment_status):
        return FeePayment.objects.create(
            student=self.student,
            academic_year=self.session.name,
            payment_method=method,
            status=payment_status,
            amount=Decimal("1250.75"),
            transaction_reference="EXISTING-REF-001",
        )

    @patch("requests.post")
    def test_online_initialization_preserves_pending_manual_payment(self, mock_post):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.MANUAL,
            FeePayment.Status.PENDING,
        )

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(mock_post.called)

        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        self.assertEqual(payment.transaction_reference, "EXISTING-REF-001")

    @patch("requests.post")
    def test_online_initialization_preserves_rejected_manual_payment(self, mock_post):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.MANUAL,
            FeePayment.Status.REJECTED,
        )

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(mock_post.called)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.REJECTED)
        self.assertEqual(payment.transaction_reference, "EXISTING-REF-001")

    @patch("requests.post")
    def test_online_initialization_does_not_reopen_rejected_online_payment(self, mock_post):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.REJECTED,
        )

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(mock_post.called)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.REJECTED)
        self.assertEqual(payment.transaction_reference, "EXISTING-REF-001")

    @patch("requests.post")
    def test_online_initialization_does_not_recreate_approved_payment(self, mock_post):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.APPROVED,
        )

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(mock_post.called)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(payment.transaction_reference, "EXISTING-REF-001")
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)

    @override_settings(PAYSTACK_SECRET_KEY="")
    @patch("requests.post")
    def test_online_initialization_returns_503_without_secret(self, mock_post):
        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(mock_post.called)
        self.assertFalse(FeePayment.objects.exists())

    @patch("requests.post")
    def test_online_initialization_handles_paystack_network_error(self, mock_post):
        import requests

        mock_post.side_effect = requests.exceptions.Timeout("Paystack timed out")

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 502)
        self.assertFalse(FeePayment.objects.exists())

    @patch("requests.post")
    def test_online_initialization_handles_invalid_json(self, mock_post):
        mock_post.return_value.json.side_effect = ValueError("Invalid JSON")

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 502)
        self.assertFalse(FeePayment.objects.exists())

    @patch("requests.post")
    def test_online_initialization_handles_incomplete_paystack_response(self, mock_post):
        mock_post.return_value.json.return_value = {
            "status": True,
            "data": {
                "reference": "TEST-REF-INCOMPLETE",
            },
        }

        response = self.client.post(
            "/api/fees/pay/online/initialize/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 502)
        self.assertFalse(FeePayment.objects.exists())

    def successful_webhook_payload(self, reference="EXISTING-REF-001"):
        return {
            "event": "charge.success",
            "data": {
                "id": 987654321,
                "reference": reference,
                "amount": 125075,
                "currency": "NGN",
                "status": "success",
                "metadata": {
                    "student_id": self.student.id,
                    "academic_year": self.session.name,
                },
            },
        }

    def post_signed_webhook(self, payload, secret="test-paystack-secret"):
        body = json.dumps(payload).encode("utf-8")
        signature = hmac.new(
            secret.encode("utf-8"),
            body,
            hashlib.sha512,
        ).hexdigest()

        return self.client.generic(
            "POST",
            "/api/fees/webhook/paystack/",
            body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_invalid_signature(self):
        payload = self.successful_webhook_payload()
        body = json.dumps(payload).encode("utf-8")

        response = self.client.generic(
            "POST",
            "/api/fees/webhook/paystack/",
            body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE="invalid-signature",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(FeePayment.objects.exists())

    @override_settings(PAYSTACK_SECRET_KEY="")
    def test_webhook_returns_503_without_secret(self):
        response = self.post_signed_webhook(
            self.successful_webhook_payload()
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(FeePayment.objects.exists())

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_underpaid_transaction(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )

        payload = self.successful_webhook_payload()
        payload["data"]["amount"] = 100

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        self.assertIsNone(payment.approved_at)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_incorrect_currency(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )

        payload = self.successful_webhook_payload()
        payload["data"]["currency"] = "USD"

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_mismatched_student_metadata(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )

        payload = self.successful_webhook_payload()
        payload["data"]["metadata"]["student_id"] = self.student.id + 100

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_unknown_transaction_reference(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )

        payload = self.successful_webhook_payload(
            reference="UNKNOWN-REFERENCE"
        )

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    @patch("fees.views.notify")
    def test_duplicate_webhook_does_not_repeat_notification(self, mock_notify):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )

        payload = self.successful_webhook_payload()

        with self.captureOnCommitCallbacks(execute=True):
            first_response = self.post_signed_webhook(payload)

        payment.refresh_from_db()
        approved_at = payment.approved_at

        with self.captureOnCommitCallbacks(execute=True):
            second_response = self.post_signed_webhook(payload)

        payment.refresh_from_db()

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(payment.approved_at, approved_at)
        self.assertEqual(payment.paystack_payment_id, "987654321")
        mock_notify.assert_called_once()

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_mismatched_academic_year(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )
        payload = self.successful_webhook_payload()
        payload["data"]["metadata"]["academic_year"] = "2099/2100"

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_manual_payment_reference(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.MANUAL,
            FeePayment.Status.PENDING,
        )
        payload = self.successful_webhook_payload()

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_invalid_transaction_status(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )
        payload = self.successful_webhook_payload()
        payload["data"]["status"] = "failed"

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_invalid_json(self):
        body = b"{invalid-json"
        signature = hmac.new(
            b"test-paystack-secret",
            body,
            hashlib.sha512,
        ).hexdigest()

        response = self.client.generic(
            "POST",
            "/api/fees/webhook/paystack/",
            body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )

        self.assertEqual(response.status_code, 400)

    @override_settings(PAYSTACK_SECRET_KEY="test-paystack-secret")
    def test_webhook_rejects_boolean_amount(self):
        payment = self.create_existing_payment(
            FeePayment.PaymentMethod.ONLINE,
            FeePayment.Status.PENDING,
        )
        payload = self.successful_webhook_payload()
        payload["data"]["amount"] = True

        response = self.post_signed_webhook(payload)

        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
