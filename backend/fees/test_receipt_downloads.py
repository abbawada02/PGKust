import importlib
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import clear_url_caches
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import CustomUser, StudentProfile
from pgms import urls as project_urls
from .models import FeePayment
from .serializers import FeePaymentSerializer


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
