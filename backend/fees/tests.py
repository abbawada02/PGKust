import tempfile
from datetime import date

from django.test import override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import CustomUser, StudentProfile
from courses.models import AcademicSession
from fees.models import FeePayment


class FeeStudentEndpointTests(APITestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.media_settings = override_settings(MEDIA_ROOT=self.media_dir.name)
        self.media_settings.enable()

        self.student_user = CustomUser.objects.create_user(
            email="fee-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD-FEE-001",
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )

        self.inactive_user = CustomUser.objects.create_user(
            email="inactive-fee-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        StudentProfile.objects.create(
            user=self.inactive_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD-FEE-002",
            admission_year=2025,
            status=StudentProfile.Status.SUSPENDED,
        )

        self.session = AcademicSession.objects.create(
            name="2026/2027",
            is_current=True,
            department_fee=100000,
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
        )

        self.status_url = "/api/fees/status/"
        self.manual_url = "/api/fees/pay/manual/"

    def tearDown(self):
        self.media_settings.disable()
        self.media_dir.cleanup()
        super().tearDown()

    def test_active_student_can_check_unpaid_fee_status(self):
        self.client.force_authenticate(user=self.student_user)

        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["academic_year"], "2026/2027")
        self.assertEqual(response.data["status"], "NOT_PAID")

    def test_active_student_can_upload_manual_payment_receipt(self):
        self.client.force_authenticate(user=self.student_user)
        receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"test receipt content",
            content_type="application/pdf",
        )

        response = self.client.post(
            self.manual_url,
            {"receipt": receipt, "amount": "100000"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["academic_year"], "2026/2027")
        self.assertEqual(response.data["payment_method"], FeePayment.PaymentMethod.MANUAL)
        self.assertEqual(response.data["status"], FeePayment.Status.PENDING)
        self.assertTrue(
            FeePayment.objects.filter(
                student=self.student,
                academic_year="2026/2027",
                status=FeePayment.Status.PENDING,
            ).exists()
        )

    def test_manual_payment_requires_receipt(self):
        self.client.force_authenticate(user=self.student_user)

        response = self.client.post(
            self.manual_url,
            {"amount": "100000"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["detail"],
            "Receipt file is required.",
        )

    def test_student_cannot_submit_duplicate_pending_manual_payment(self):
        FeePayment.objects.create(
            student=self.student,
            academic_year="2026/2027",
            amount="100000",
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.PENDING,
        )
        self.client.force_authenticate(user=self.student_user)

        receipt = SimpleUploadedFile(
            "second-receipt.pdf",
            b"another receipt",
            content_type="application/pdf",
        )
        response = self.client.post(
            self.manual_url,
            {"receipt": receipt, "amount": "100000"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(FeePayment.objects.filter(student=self.student).count(), 1)

    def test_inactive_student_cannot_check_fee_status(self):
        self.client.force_authenticate(user=self.inactive_user)

        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_inactive_student_cannot_submit_manual_payment(self):
        self.client.force_authenticate(user=self.inactive_user)
        receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"test receipt content",
            content_type="application/pdf",
        )

        response = self.client.post(
            self.manual_url,
            {"receipt": receipt, "amount": "100000"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(FeePayment.objects.count(), 0)

class FeePaystackTests(APITestCase):
    def setUp(self):
        from datetime import date

        self.student_user = CustomUser.objects.create_user(
            email="paystack-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD-PAY-001",
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        AcademicSession.objects.create(
            name="2026/2027",
            is_current=True,
            department_fee=100000,
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
        )
        self.online_url = "/api/fees/pay/online/initialize/"
        self.webhook_url = "/api/fees/webhook/paystack/"

    def test_online_payment_initialization_saves_pending_payment(self):
        from unittest.mock import patch, Mock

        self.client.force_authenticate(user=self.student_user)
        mocked_response = Mock()
        mocked_response.json.return_value = {
            "status": True,
            "data": {
                "reference": "PAY-TEST-001",
                "authorization_url": "https://checkout.paystack.com/test",
            },
        }

        with patch("requests.post", return_value=mocked_response) as mock_post:
            response = self.client.post(
                self.online_url,
                {"amount": 100000},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["reference"], "PAY-TEST-001")
        self.assertEqual(
            response.data["authorization_url"],
            "https://checkout.paystack.com/test",
        )
        mock_post.assert_called_once()

        payment = FeePayment.objects.get(student=self.student)
        self.assertEqual(payment.amount, 100000)
        self.assertEqual(payment.payment_method, FeePayment.PaymentMethod.ONLINE)
        self.assertEqual(payment.status, FeePayment.Status.PENDING)
        self.assertEqual(payment.transaction_reference, "PAY-TEST-001")

    def test_failed_paystack_initialization_returns_bad_gateway(self):
        from unittest.mock import patch, Mock

        self.client.force_authenticate(user=self.student_user)
        mocked_response = Mock()
        mocked_response.json.return_value = {"status": False}

        with patch("requests.post", return_value=mocked_response):
            response = self.client.post(
                self.online_url,
                {"amount": 100000},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertFalse(FeePayment.objects.filter(student=self.student).exists())

    def test_approved_fee_cannot_initialize_another_payment(self):
        from unittest.mock import patch

        FeePayment.objects.create(
            student=self.student,
            academic_year="2026/2027",
            amount=100000,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.APPROVED,
        )
        self.client.force_authenticate(user=self.student_user)

        with patch("requests.post") as mock_post:
            response = self.client.post(
                self.online_url,
                {"amount": 100000},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        mock_post.assert_not_called()

    def test_webhook_rejects_invalid_signature(self):
        response = self.client.post(
            self.webhook_url,
            {"event": "charge.success", "data": {"reference": "PAY-UNKNOWN"}},
            format="json",
            HTTP_X_PAYSTACK_SIGNATURE="invalid-signature",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_valid_successful_webhook_approves_payment(self):
        import hashlib
        import hmac
        import json
        from unittest.mock import patch

        payment = FeePayment.objects.create(
            student=self.student,
            academic_year="2026/2027",
            amount=100000,
            payment_method=FeePayment.PaymentMethod.ONLINE,
            status=FeePayment.Status.PENDING,
            transaction_reference="PAY-WEBHOOK-001",
        )
        payload = {
            "event": "charge.success",
            "data": {"reference": "PAY-WEBHOOK-001"},
        }
        body = json.dumps(payload).encode("utf-8")
        signature = hmac.new(
            b"sk_test_local_only",
            body,
            hashlib.sha512,
        ).hexdigest()

        with patch("fees.views.notify") as mocked_notify:
            response = self.client.generic(
                "POST",
                self.webhook_url,
                body,
                content_type="application/json",
                HTTP_X_PAYSTACK_SIGNATURE=signature,
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.status, FeePayment.Status.APPROVED)
        self.assertIsNotNone(payment.approved_at)
        mocked_notify.assert_called_once()

class FeeAdminEndpointTests(APITestCase):
    def setUp(self):
        self.admin_user = CustomUser.objects.create_user(
            email="fee-admin@example.com",
            password="test-password",
            role=CustomUser.Role.ADMIN,
        )
        self.student_user = CustomUser.objects.create_user(
            email="fee-admin-student@example.com",
            password="test-password",
            role=CustomUser.Role.STUDENT,
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            programme=StudentProfile.Programme.PHD,
            matric_number="PHD-ADMIN-FEE-001",
            admission_year=2025,
            status=StudentProfile.Status.ACTIVE,
        )
        self.payment = FeePayment.objects.create(
            student=self.student,
            academic_year="2026/2027",
            amount=100000,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.PENDING,
        )
        self.list_url = "/api/fees/admin/list/"
        self.approve_url = f"/api/fees/admin/{self.payment.pk}/approve/"

    def test_admin_can_list_fee_payments(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], self.payment.pk)

    def test_admin_can_filter_fee_payments_by_status(self):
        FeePayment.objects.create(
            student=StudentProfile.objects.create(
                user=CustomUser.objects.create_user(
                    email="approved-fee-student@example.com",
                    password="test-password",
                    role=CustomUser.Role.STUDENT,
                ),
                programme=StudentProfile.Programme.PHD,
                matric_number="PHD-ADMIN-FEE-002",
                admission_year=2025,
                status=StudentProfile.Status.ACTIVE,
            ),
            academic_year="2026/2027",
            amount=100000,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            status=FeePayment.Status.APPROVED,
        )
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.get(self.list_url, {"status": "APPROVED"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["status"], FeePayment.Status.APPROVED)

    def test_student_cannot_list_fee_payments_as_admin(self):
        self.client.force_authenticate(user=self.student_user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_approve_pending_fee_payment(self):
        from unittest.mock import patch

        self.client.force_authenticate(user=self.admin_user)

        with patch("fees.views.notify") as mocked_notify:
            response = self.client.post(
                self.approve_url,
                {"action": "approve"},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, FeePayment.Status.APPROVED)
        self.assertIsNotNone(self.payment.approved_at)
        mocked_notify.assert_called_once()

    def test_admin_can_reject_fee_payment_with_reason(self):
        from unittest.mock import patch

        self.client.force_authenticate(user=self.admin_user)

        with patch("fees.views.notify") as mocked_notify:
            response = self.client.post(
                self.approve_url,
                {"action": "reject", "reason": "Receipt is unclear."},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, FeePayment.Status.REJECTED)
        self.assertEqual(self.payment.rejection_reason, "Receipt is unclear.")
        mocked_notify.assert_called_once()

    def test_admin_invalid_fee_action_returns_bad_request(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(
            self.approve_url,
            {"action": "archive"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_approve_endpoint_returns_not_found_for_missing_payment(self):
        self.client.force_authenticate(user=self.admin_user)

        response = self.client.post(
            "/api/fees/admin/999999/approve/",
            {"action": "approve"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_student_cannot_approve_fee_payment(self):
        self.client.force_authenticate(user=self.student_user)

        response = self.client.post(
            self.approve_url,
            {"action": "approve"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, FeePayment.Status.PENDING)
