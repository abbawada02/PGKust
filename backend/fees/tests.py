import hashlib
import hmac
import importlib
import json
import tempfile
from datetime import datetime, timezone as datetime_timezone
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import clear_url_caches, reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import CustomUser, StudentProfile
from courses.models import AcademicSession
from notifications.models import Notification
from pgms import urls as project_urls
from .models import FeePayment
from .serializers import FeePaymentSerializer

TEST_PAYSTACK_SECRET = "test-only-paystack-secret"


class DepartmentFeePaymentTests(TestCase):
    official_fee = Decimal("1250.75")

    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.session = AcademicSession.objects.create(
            name="2026/2027",
            is_current=True,
            department_fee=self.official_fee,
            start_date="2026-09-01",
            end_date="2027-07-31",
        )
        user = get_user_model().objects.create_user(
            email="fee-student@example.com",
            password="test-password",
            role="STUDENT",
            first_name="Fee",
            last_name="Student",
        )
        self.student = StudentProfile.objects.create(
            user=user,
            programme="MSC",
            matric_number="FEE/TEST/001",
            admission_year=2026,
            status="ACTIVE",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=user)
        self.manual_url = reverse("fees:pay_manual")
        self.online_url = reverse("fees:pay_online_init")
        self.webhook_url = reverse("fees:paystack_webhook")

    def _manual_payment(self, amount):
        receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"%PDF-1.4 test receipt",
            content_type="application/pdf",
        )
        return self.client.post(
            self.manual_url,
            {"amount": amount, "receipt": receipt},
            format="multipart",
        )

    def _configure_successful_paystack_response(self, mock_post):
        mock_post.return_value.json.return_value = {
            "status": True,
            "data": {
                "reference": "paystack-test-reference",
                "authorization_url": "https://checkout.paystack.com/test",
            },
        }

    def _create_online_payment(self, reference="current-reference", student=None):
        return FeePayment.objects.create(
            student=student or self.student,
            academic_year=self.session.name,
            amount=self.official_fee,
            payment_method=FeePayment.PaymentMethod.ONLINE,
            status=FeePayment.Status.PENDING,
            transaction_reference=reference,
        )

    def _successful_webhook_payload(
        self,
        reference,
        amount=None,
        student_id=None,
        academic_year=None,
    ):
        return {
            "event": "charge.success",
            "data": {
                "reference": reference,
                "amount": amount if amount is not None else int(self.official_fee * 100),
                "currency": "NGN",
                "status": "success",
                "metadata": {
                    "student_id": student_id if student_id is not None else self.student.id,
                    "academic_year": academic_year if academic_year is not None else self.session.name,
                },
            },
        }

    def _post_signed_webhook(
        self,
        payload,
        configured_secret=TEST_PAYSTACK_SECRET,
        signature=None,
    ):
        raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if signature is None:
            signature = hmac.new(
                TEST_PAYSTACK_SECRET.encode("utf-8"),
                raw_body,
                hashlib.sha512,
            ).hexdigest()
        with override_settings(PAYSTACK_SECRET_KEY=configured_secret):
            return self.client.post(
                self.webhook_url,
                data=raw_body,
                content_type="application/json",
                HTTP_X_PAYSTACK_SIGNATURE=signature,
            )

    def _assert_missing_session_error(self, response):
        self.assertGreaterEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(
            response.status_code < status.HTTP_500_INTERNAL_SERVER_ERROR
            or response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        )

    def test_manual_payment_ignores_client_amount_of_one(self):
        response = self._manual_payment("1")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, self.official_fee)

    def test_manual_payment_ignores_nonnumeric_client_amount(self):
        self.client.raise_request_exception = False

        response = self._manual_payment("not-a-number")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, self.official_fee)

    def test_manual_payment_validation_error_uses_standard_error_envelope(self):
        response = self.client.post(
            self.manual_url,
            {"amount": "1"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.json(),
            {
                "success": False,
                "status_code": status.HTTP_400_BAD_REQUEST,
                "errors": {"detail": "Receipt file is required."},
            },
        )

    @patch("requests.post")
    def test_online_payment_uses_official_fee_for_manipulated_amount(self, mock_post):
        self._configure_successful_paystack_response(mock_post)

        response = self.client.post(
            self.online_url,
            {"amount": "1"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_post.assert_called_once()
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["amount"], 125075)
        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, self.official_fee)

    @patch("requests.post")
    def test_online_payment_ignores_nonnumeric_client_amount(self, mock_post):
        self.client.raise_request_exception = False
        self._configure_successful_paystack_response(mock_post)

        response = self.client.post(
            self.online_url,
            {"amount": "not-a-number"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_post.assert_called_once()
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["amount"], 125075)
        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, self.official_fee)

    @patch("requests.post")
    def test_online_initialization_preserves_pending_manual_payment(self, mock_post):
        self._configure_successful_paystack_response(mock_post)
        payment = FeePayment.objects.create(
            student=self.student,
            academic_year=self.session.name,
            amount=Decimal("750.00"),
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.PENDING,
            receipt_file="fee_receipts/manual/receipt.pdf",
        )

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            response.json(),
            {
                "success": False,
                "status_code": status.HTTP_409_CONFLICT,
                "errors": {
                    "detail": "An existing payment must be resolved before checkout."
                },
            },
        )
        mock_post.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        self.assertEqual(payment.amount, Decimal("750.00"))
        self.assertEqual(payment.receipt_file.name, "fee_receipts/manual/receipt.pdf")
        self.assertIsNone(payment.transaction_reference)
        self.assertEqual(payment.paystack_payment_id, "")
        self.assertEqual(payment.rejection_reason, "")

    @patch("requests.post")
    def test_online_initialization_preserves_rejected_manual_payment(self, mock_post):
        self._configure_successful_paystack_response(mock_post)
        payment = FeePayment.objects.create(
            student=self.student,
            academic_year=self.session.name,
            amount=Decimal("750.00"),
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.REJECTED,
            receipt_file="fee_receipts/manual/rejected-receipt.pdf",
            rejection_reason="Receipt could not be verified.",
        )

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        mock_post.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(payment.status, FeePayment.Status.REJECTED)
        self.assertEqual(payment.amount, Decimal("750.00"))
        self.assertEqual(payment.receipt_file.name, "fee_receipts/manual/rejected-receipt.pdf")
        self.assertIsNone(payment.transaction_reference)
        self.assertEqual(payment.paystack_payment_id, "")
        self.assertEqual(payment.rejection_reason, "Receipt could not be verified.")

    @patch("requests.post")
    def test_online_initialization_does_not_reopen_rejected_online_payment(self, mock_post):
        self._configure_successful_paystack_response(mock_post)
        payment = self._create_online_payment(reference="rejected-reference")
        payment.status = FeePayment.Status.REJECTED
        payment.rejection_reason = "Previous transaction was rejected."
        payment.save(update_fields=["status", "rejection_reason"])

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        mock_post.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.ONLINE)
        self.assertEqual(payment.status, FeePayment.Status.REJECTED)
        self.assertEqual(payment.amount, self.official_fee)
        self.assertEqual(payment.transaction_reference, "rejected-reference")
        self.assertEqual(payment.rejection_reason, "Previous transaction was rejected.")

    @patch("requests.post")
    def test_online_initialization_does_not_recreate_manual_approved_payment(self, mock_post):
        self._configure_successful_paystack_response(mock_post)
        payment = FeePayment.objects.create(
            student=self.student,
            academic_year=self.session.name,
            amount=self.official_fee,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.APPROVED,
        )

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        mock_post.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)

    @patch("requests.post")
    def test_online_initialization_does_not_recreate_online_approved_payment(self, mock_post):
        self._configure_successful_paystack_response(mock_post)
        payment = self._create_online_payment(reference="approved-reference")
        payment.status = FeePayment.Status.APPROVED
        payment.save(update_fields=["status"])

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        mock_post.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(payment.transaction_reference, "approved-reference")
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)

    @patch("requests.post")
    def test_online_reinitialization_replaces_only_pending_online_reference(self, mock_post):
        payment = self._create_online_payment(reference="older-reference")
        mock_post.return_value.json.return_value = {
            "status": True,
            "data": {
                "reference": "new-reference",
                "authorization_url": "https://checkout.paystack.com/new",
            },
        }

        response = self.client.post(self.online_url, {"amount": "1"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["reference"], "new-reference")
        mock_post.assert_called_once()
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.ONLINE)
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        self.assertEqual(payment.amount, self.official_fee)
        self.assertEqual(payment.transaction_reference, "new-reference")
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)

    def test_manual_payment_is_rejected_without_current_session(self):
        self.session.is_current = False
        self.session.save(update_fields=["is_current"])

        response = self._manual_payment("1")

        self._assert_missing_session_error(response)
        self.assertFalse(FeePayment.objects.filter(student=self.student).exists())

    @patch("requests.post")
    def test_online_payment_is_rejected_without_current_session(self, mock_post):
        self.session.is_current = False
        self.session.save(update_fields=["is_current"])
        self._configure_successful_paystack_response(mock_post)

        response = self.client.post(
            self.online_url,
            {"amount": "1"},
            format="json",
        )

        self._assert_missing_session_error(response)
        self.assertFalse(FeePayment.objects.filter(student=self.student).exists())
        mock_post.assert_not_called()

    def test_paystack_webhook_rejects_invalid_signature(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(payment.transaction_reference)

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload, signature="invalid-signature")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_returns_503_when_secret_is_unset(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(payment.transaction_reference)

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload, configured_secret="")

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_underpaid_transaction(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(
            payment.transaction_reference,
            amount=int(self.official_fee * 100) - 1,
        )

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_incorrect_currency(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(payment.transaction_reference)
        payload["data"]["currency"] = "USD"

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_non_success_transaction_status(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(payment.transaction_reference)
        payload["data"]["status"] = "failed"

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_overpayment(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(
            payment.transaction_reference,
            amount=int(self.official_fee * 100) + 1,
        )

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_malformed_references(self):
        payment = self._create_online_payment()
        invalid_references = (None, "", " reference ", 123)

        with patch("fees.views.notify") as mock_notify:
            for reference in invalid_references:
                with self.subTest(reference=reference):
                    payload = self._successful_webhook_payload(reference)
                    response = self._post_signed_webhook(payload)
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_400_BAD_REQUEST,
                    )

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_rejects_malformed_metadata(self):
        payment = self._create_online_payment()
        invalid_metadata = (
            None,
            {"student_id": True, "academic_year": self.session.name},
            {"student_id": self.student.id, "academic_year": ""},
        )

        with patch("fees.views.notify") as mock_notify:
            for metadata in invalid_metadata:
                with self.subTest(metadata=metadata):
                    payload = self._successful_webhook_payload(
                        payment.transaction_reference
                    )
                    payload["data"]["metadata"] = metadata
                    response = self._post_signed_webhook(payload)
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_400_BAD_REQUEST,
                    )

        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_returns_400_for_malformed_success_payloads(self):
        malformed_payloads = [
            {"event": "charge.success"},
            {"event": "charge.success", "data": {}},
        ]
        self.client.raise_request_exception = False

        for payload in malformed_payloads:
            with self.subTest(payload=payload):
                response = self._post_signed_webhook(payload)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_paystack_webhook_returns_400_for_malformed_json(self):
        payment = self._create_online_payment()
        raw_body = b'{"event":"charge.success","data":'
        signature = hmac.new(
            TEST_PAYSTACK_SECRET.encode("utf-8"),
            raw_body,
            hashlib.sha512,
        ).hexdigest()
        self.client.raise_request_exception = False

        with override_settings(PAYSTACK_SECRET_KEY=TEST_PAYSTACK_SECRET):
            response = self.client.post(
                self.webhook_url,
                data=raw_body,
                content_type="application/json",
                HTTP_X_PAYSTACK_SIGNATURE=signature,
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)

    def test_paystack_webhook_matches_superseded_reference_using_metadata(self):
        payment = self._create_online_payment(reference="latest-reference")
        payload = self._successful_webhook_payload("superseded-reference")

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(payment.transaction_reference, "latest-reference")
        mock_notify.assert_called_once()

    def test_paystack_webhook_rejects_reference_with_mismatched_student_metadata(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(
            payment.transaction_reference,
            student_id=self.student.id + 1,
        )

        with patch("fees.views.notify") as mock_notify:
            response = self._post_signed_webhook(payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        mock_notify.assert_not_called()

    def test_paystack_webhook_duplicate_delivery_does_not_repeat_side_effects(self):
        payment = self._create_online_payment()
        payload = self._successful_webhook_payload(payment.transaction_reference)
        first_approval = datetime(2026, 12, 4, tzinfo=datetime_timezone.utc)
        duplicate_approval = datetime(2026, 12, 5, tzinfo=datetime_timezone.utc)

        with (
            patch("fees.views.notify") as mock_notify,
            patch(
                "fees.views.timezone.now",
                side_effect=[first_approval, duplicate_approval],
            ) as mock_now,
        ):
            first_response = self._post_signed_webhook(payload)
            payment.refresh_from_db()
            first_approved_at = payment.approved_at
            duplicate_response = self._post_signed_webhook(payload)

        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        self.assertEqual(duplicate_response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertEqual(first_approved_at, first_approval)
        self.assertEqual(payment.approved_at, first_approval)
        mock_now.assert_called_once()
        mock_notify.assert_called_once()

    @patch("requests.post")
    def test_online_payment_returns_503_without_secret_and_skips_paystack(self, mock_post):
        self._configure_successful_paystack_response(mock_post)

        with override_settings(PAYSTACK_SECRET_KEY=""):
            response = self.client.post(
                self.online_url,
                {"amount": "1"},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        mock_post.assert_not_called()
        self.assertFalse(FeePayment.objects.filter(student=self.student).exists())


class FeeReceiptDownloadAPITests(APITestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(
            MEDIA_ROOT=self.media_directory.name,
            DEBUG=True,
        )
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        original_urlpatterns = project_urls.urlpatterns
        importlib.reload(project_urls)
        clear_url_caches()

        def restore_urlpatterns():
            project_urls.urlpatterns = original_urlpatterns
            clear_url_caches()

        self.addCleanup(restore_urlpatterns)

        self.owner = self._create_student(
            'receipt-owner@example.com', 'RCPT-001'
        )
        self.other_student = self._create_student(
            'receipt-other@example.com', 'RCPT-002'
        )
        self.admin = CustomUser.objects.create_user(
            email='receipt-admin@example.com',
            password='test-password',
            role=CustomUser.Role.ADMIN,
        )
        self.fee = FeePayment.objects.create(
            student=self.owner,
            academic_year='2025/2026',
            amount='1000.00',
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.PENDING,
            receipt_file=SimpleUploadedFile(
                'receipt.pdf',
                b'%PDF-1.4 receipt',
                content_type='application/pdf',
            ),
        )
        self.download_url = f'/api/fees/{self.fee.pk}/receipt/'

    def _create_student(self, email, matric_number):
        user = CustomUser.objects.create_user(
            email=email,
            password='test-password',
            role=CustomUser.Role.STUDENT,
        )
        return StudentProfile.objects.create(
            user=user,
            programme=StudentProfile.Programme.MSC,
            matric_number=matric_number,
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )

    def _assert_download_response(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", response.get("Content-Disposition", "").lower())
        self.assertIn("receipt.pdf", response.get("Content-Disposition", ""))
        try:
            self.assertEqual(
                b"".join(response.streaming_content),
                b"%PDF-1.4 receipt",
            )
        finally:
            response.close()

    def test_receipt_owner_can_download_receipt(self):
        self.client.force_authenticate(self.owner.user)
        response = self.client.get(self.download_url)

        self._assert_download_response(response)

    def test_admin_can_download_receipt(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get(self.download_url)

        self._assert_download_response(response)

    def test_other_student_cannot_download_receipt(self):
        self.client.force_authenticate(self.other_student.user)
        response = self.client.get(self.download_url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_anonymous_user_cannot_download_receipt(self):
        response = self.client.get(self.download_url)

        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_payment_without_receipt_file_returns_not_found(self):
        payment = FeePayment.objects.create(
            student=self.other_student,
            academic_year='2025/2026',
            amount='1000.00',
            payment_method=FeePayment.PaymentMethod.ONLINE,
            status=FeePayment.Status.PENDING,
        )
        self.client.force_authenticate(self.other_student.user)
        response = self.client.get(f'/api/fees/{payment.pk}/receipt/')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_nonexistent_payment_returns_not_found(self):
        self.client.force_authenticate(self.owner.user)
        response = self.client.get(
            f'/api/fees/{self.fee.pk + 1000000}/receipt/'
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_receipt_with_deleted_stored_file_returns_not_found(self):
        self.fee.receipt_file.storage.delete(self.fee.receipt_file.name)
        self.client.force_authenticate(self.owner.user)
        response = self.client.get(self.download_url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_fee_payment_serializer_does_not_expose_raw_receipt_url(self):
        serialized = FeePaymentSerializer(self.fee).data

        self.assertNotIn(self.fee.receipt_file.url, str(serialized))

    def test_fee_payment_serializer_uses_protected_receipt_endpoint(self):
        serialized = FeePaymentSerializer(self.fee).data

        self.assertEqual(
            serialized["receipt_file"],
            f"/api/fees/{self.fee.pk}/receipt/",
        )
        self.assertNotIn(self.fee.receipt_file.url, str(serialized))

    def test_fee_payment_serializer_returns_null_without_receipt(self):
        payment = FeePayment.objects.create(
            student=self.other_student,
            academic_year='2025/2026',
            amount='1000.00',
            payment_method=FeePayment.PaymentMethod.ONLINE,
            status=FeePayment.Status.PENDING,
        )

        serialized = FeePaymentSerializer(payment).data

        self.assertIsNone(serialized["receipt_file"])

    def test_raw_media_url_cannot_bypass_receipt_download(self):
        response = self.client.get(self.fee.receipt_file.url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class FeePaymentRegressionTests(APITestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.user = CustomUser.objects.create_user(
            email='fee-student@example.com',
            password='test-password',
            first_name='Fee',
            last_name='Student',
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.user,
            programme=StudentProfile.Programme.MSC,
            matric_number='FEE-001',
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(self.user)
        self.status_url = reverse('fees:fee_status')
        self.manual_payment_url = reverse('fees:pay_manual')
        self.online_payment_url = reverse('fees:pay_online_init')

    def _create_session(self, *, is_current=True):
        return AcademicSession.objects.create(
            name='2025/2026',
            is_current=is_current,
            department_fee='1000.00',
            start_date='2025-09-01',
            end_date='2026-07-31',
        )

    def _receipt(self, filename='receipt.pdf'):
        return SimpleUploadedFile(
            filename,
            b'payment receipt',
            content_type='application/pdf',
        )

    def test_rejected_manual_payment_is_retried_without_duplicate_record(self):
        session = self._create_session()
        rejected = FeePayment.objects.create(
            student=self.student,
            academic_year=session.name,
            amount='500.00',
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.REJECTED,
            rejection_reason='Unreadable receipt.',
        )
        self.client.raise_request_exception = False

        response = self.client.post(
            self.manual_payment_url,
            {'amount': '1', 'receipt': self._receipt('replacement.pdf')},
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        rejected.refresh_from_db()
        self.assertEqual(rejected.status, FeePayment.Status.PENDING)
        self.assertEqual(rejected.amount, Decimal('1000.00'))
        self.assertEqual(rejected.payment_method, FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(rejected.rejection_reason, '')
        self.assertEqual(rejected.receipt_file.name.split('/')[-1], 'replacement.pdf')
        self.assertEqual(
            FeePayment.objects.filter(
                student=self.student,
                academic_year=session.name,
            ).count(),
            1,
        )

    def test_fee_endpoints_return_bad_request_without_active_session(self):
        self._create_session(is_current=False)
        expected = {'detail': 'No active academic session'}

        status_response = self.client.get(self.status_url)
        self.assertEqual(status_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(status_response.data, expected)

        manual_response = self.client.post(
            self.manual_payment_url,
            {'amount': '1000.00', 'receipt': self._receipt()},
            format='multipart',
        )
        self.assertEqual(manual_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(manual_response.data, expected)

        paystack_response = Mock()
        paystack_response.json.return_value = {
            'status': True,
            'data': {
                'reference': 'fee-ref-001',
                'authorization_url': 'https://paystack.example/authorize',
            },
        }
        with patch('requests.post', return_value=paystack_response) as post:
            online_response = self.client.post(
                self.online_payment_url,
                {'amount': '1000'},
                format='json',
            )

        self.assertEqual(online_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(online_response.data, expected)
        post.assert_not_called()
        self.assertFalse(FeePayment.objects.exists())

    def test_fee_endpoints_use_configured_active_session(self):
        session = self._create_session()

        status_response = self.client.get(self.status_url)
        self.assertEqual(status_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            status_response.data,
            {'academic_year': session.name, 'status': 'NOT_PAID'},
        )

        manual_response = self.client.post(
            self.manual_payment_url,
            {'amount': '1000.00', 'receipt': self._receipt()},
            format='multipart',
        )
        self.assertEqual(manual_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(manual_response.data['academic_year'], session.name)
        manual_payment_id = manual_response.data['id']

        online_user = CustomUser.objects.create_user(
            email='fee-online-student@example.com',
            password='test-password',
            first_name='Online',
            last_name='Student',
            role=CustomUser.Role.STUDENT,
        )
        online_student = StudentProfile.objects.create(
            user=online_user,
            programme=StudentProfile.Programme.MSC,
            matric_number='FEE-002',
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        self.client.force_authenticate(online_user)

        paystack_response = Mock()
        paystack_response.json.return_value = {
            'status': True,
            'data': {
                'reference': 'fee-ref-002',
                'authorization_url': 'https://paystack.example/authorize',
            },
        }
        with patch('requests.post', return_value=paystack_response) as post:
            online_response = self.client.post(
                self.online_payment_url,
                {'amount': '1000'},
                format='json',
            )

        self.assertEqual(online_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            post.call_args.kwargs['json']['metadata']['academic_year'],
            session.name,
        )
        self.assertEqual(
            FeePayment.objects.filter(
                student=self.student,
                academic_year=session.name,
            ).count(),
            1,
        )
        self.assertEqual(
            FeePayment.objects.get(
                student=self.student,
                academic_year=session.name,
            ).pk,
            manual_payment_id,
        )
        self.assertEqual(
            FeePayment.objects.filter(
                student=online_student,
                academic_year=session.name,
            ).count(),
            1,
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
