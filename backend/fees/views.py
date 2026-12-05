import os
import hashlib
import hmac
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser

from accounts.permissions import IsAdmin, IsActiveStudent
from notifications.utils import notify
from .models import FeePayment
from .serializers import FeePaymentSerializer


def _current_academic_session():
    """Return the configured current academic session, if one exists."""
    from courses.models import AcademicSession
    return AcademicSession.objects.filter(is_current=True).first()


def _current_academic_year():
    """Returns the academic year identifier that fee payments are tracked against.

    This must match `courses.models.AcademicSession.name` for the session that is
    currently active, since course allocations/enrollments/materials access are
    all keyed off that session's name (see MaterialListView and accounts.mixins).
    """
    from courses.models import AcademicSession
    return AcademicSession.objects.filter(is_current=True).values_list(
        "name", flat=True
    ).first()


class FeeStatusView(APIView):
    """GET /api/fees/status/  — student checks their fee status for current year."""
    permission_classes = [IsActiveStudent]

    def get(self, request):
        year = _current_academic_year()
        if year is None:
            return Response({"detail": "No active academic session"}, status=400)
        try:
            fee = FeePayment.objects.get(
                student=request.user.student_profile, academic_year=year
            )
            return Response(FeePaymentSerializer(fee).data)
        except FeePayment.DoesNotExist:
            return Response({"academic_year": year, "status": "NOT_PAID"})


class FeeReceiptDownloadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            payment = FeePayment.objects.select_related("student__user").get(pk=pk)
        except FeePayment.DoesNotExist:
            return Response(
                {"detail": "Payment not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        user = request.user
        if user.is_student:
            student = getattr(user, "student_profile", None)
            if student is None or student.pk != payment.student_id:
                return Response(
                    {"detail": "You are not authorized to download this receipt."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        elif not user.is_admin_user:
            return Response(
                {"detail": "You are not authorized to download this receipt."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not payment.receipt_file or not payment.receipt_file.name:
            return Response(
                {"detail": "Receipt file not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            file_handle = payment.receipt_file.open("rb")
        except (OSError, ValueError):
            return Response(
                {"detail": "Receipt file not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        return FileResponse(
            file_handle,
            as_attachment=True,
            filename=os.path.basename(payment.receipt_file.name),
        )


class ManualPaymentView(APIView):
    """POST /api/fees/pay/manual/  — student uploads receipt."""
    permission_classes = [IsActiveStudent]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        session = _current_academic_session()
        if session is None:
            return Response(
                {"detail": "No active academic session"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        year = session.name

        if FeePayment.objects.filter(
            student=request.user.student_profile,
            academic_year=year,
            status__in=[FeePayment.Status.APPROVED, FeePayment.Status.PENDING],
        ).exists():
            return Response(
                {"detail": "A payment record already exists for this year."},
                status=400
            )

        receipt = request.FILES.get("receipt")
        if not receipt:
            return Response({"detail": "Receipt file is required."}, status=400)

        fee = FeePayment.objects.filter(
            student=request.user.student_profile,
            academic_year=year,
            status=FeePayment.Status.REJECTED,
        ).first()
        if fee:
            fee.amount = session.department_fee
            fee.payment_method = FeePayment.PaymentMethod.MANUAL
            fee.receipt_file = receipt
            fee.status = FeePayment.Status.PENDING
            fee.rejection_reason = ""
            fee.approved_at = None
            fee.approved_by = None
            fee.transaction_reference = None
            fee.paystack_payment_id = ""
            fee.save()
            return Response(FeePaymentSerializer(fee).data)

        fee = FeePayment.objects.create(
            student=request.user.student_profile,
            academic_year=year,
            amount=session.department_fee,
            payment_method=FeePayment.PaymentMethod.MANUAL,
            receipt_file=receipt,
            status=FeePayment.Status.PENDING,
        )
        return Response(FeePaymentSerializer(fee).data, status=201)


class InitiateOnlinePaymentView(APIView):
    """POST /api/fees/pay/online/initialize/  — returns Paystack authorization URL."""
    permission_classes = [IsActiveStudent]

    def post(self, request):
        secret_key = getattr(settings, "PAYSTACK_SECRET_KEY", "")
        if not isinstance(secret_key, str) or not secret_key.strip():
            return Response(
                {"detail": "Paystack is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        session = _current_academic_session()
        if session is None:
            return Response(
                {"detail": "No active academic session"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        year = session.name
        student = request.user.student_profile
        existing_payment = FeePayment.objects.filter(
            student=student,
            academic_year=year,
        ).first()
        if existing_payment is not None:
            if existing_payment.status == FeePayment.Status.APPROVED:
                return Response({"detail": "Fee already paid for this year."}, status=400)
            if (
                existing_payment.payment_method != FeePayment.PaymentMethod.ONLINE
                or existing_payment.status != FeePayment.Status.PENDING
            ):
                return Response(
                    {"detail": "An existing payment must be resolved before checkout."},
                    status=status.HTTP_409_CONFLICT,
                )

        amount_kobo = int(session.department_fee * Decimal("100"))
        payload = {
            "email": request.user.email,
            "amount": amount_kobo,
            "metadata": {
                "student_id": student.id,
                "academic_year": year,
            },
        }
        import requests as http_req
        headers = {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}
        resp = http_req.post(
            "https://api.paystack.co/transaction/initialize",
            json=payload,
            headers=headers,
            timeout=15,
        )
        data = resp.json()
        if not data.get("status"):
            return Response({"detail": "Paystack initialization failed."}, status=502)

        with transaction.atomic():
            fee, created = FeePayment.objects.select_for_update().get_or_create(
                student=student,
                academic_year=year,
                defaults={
                    "payment_method": FeePayment.PaymentMethod.ONLINE,
                    "status": FeePayment.Status.PENDING,
                    "transaction_reference": data["data"]["reference"],
                    "amount": session.department_fee,
                },
            )
            if not created:
                if fee.status == FeePayment.Status.APPROVED:
                    return Response(
                        {"detail": "Fee already paid for this year."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if (
                    fee.payment_method != FeePayment.PaymentMethod.ONLINE
                    or fee.status != FeePayment.Status.PENDING
                ):
                    return Response(
                        {"detail": "An existing payment must be resolved before checkout."},
                        status=status.HTTP_409_CONFLICT,
                    )
                fee.transaction_reference = data["data"]["reference"]
                fee.amount = session.department_fee
                fee.save(update_fields=["transaction_reference", "amount"])
        return Response({
            "authorization_url": data["data"]["authorization_url"],
            "reference": data["data"]["reference"],
        })


@method_decorator(csrf_exempt, name="dispatch")
class PaystackWebhookView(APIView):
    """POST /api/fees/webhook/paystack/  — Paystack server-to-server webhook."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        secret_key = getattr(settings, "PAYSTACK_SECRET_KEY", "")
        if not isinstance(secret_key, str) or not secret_key.strip():
            return Response(
                {"detail": "Paystack is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        signature = request.headers.get("X-Paystack-Signature", "")
        if (
            not isinstance(signature, str)
            or len(signature) != hashlib.sha512().digest_size * 2
            or any(character not in "0123456789abcdefABCDEF" for character in signature)
        ):
            return Response(
                {"detail": "Invalid Paystack signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        body = request.body
        expected = hmac.new(
            secret_key.encode("utf-8"), body, hashlib.sha512
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return Response(
                {"detail": "Invalid Paystack signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payload = request.data
        if not isinstance(payload, dict):
            return Response(
                {"detail": "Malformed Paystack payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event = payload.get("event")
        if not isinstance(event, str) or not event:
            return Response(
                {"detail": "Malformed Paystack event."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if event != "charge.success":
            return Response(status=200)

        data = payload.get("data")
        if not isinstance(data, dict):
            return Response(
                {"detail": "Malformed Paystack transaction data."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ref = data.get("reference")
        if not isinstance(ref, str) or not ref.strip() or ref != ref.strip():
            return Response(
                {"detail": "Invalid Paystack transaction reference."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        amount = data.get("amount")
        currency = data.get("currency")
        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or currency != "NGN"
            or data.get("status") != "success"
        ):
            return Response(
                {"detail": "Invalid Paystack transaction details."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            return Response(
                {"detail": "Invalid Paystack transaction metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        raw_student_id = metadata.get("student_id")
        if isinstance(raw_student_id, bool):
            return Response(
                {"detail": "Invalid Paystack transaction metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if isinstance(raw_student_id, int):
            student_id = raw_student_id
        elif isinstance(raw_student_id, str) and raw_student_id.isdecimal():
            student_id = int(raw_student_id)
        else:
            return Response(
                {"detail": "Invalid Paystack transaction metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        academic_year = metadata.get("academic_year")
        if student_id < 1 or not isinstance(academic_year, str) or not academic_year.strip():
            return Response(
                {"detail": "Invalid Paystack transaction metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payment_id = data.get("id")
        if payment_id is not None:
            if isinstance(payment_id, bool) or not isinstance(payment_id, (int, str)):
                return Response(
                    {"detail": "Invalid Paystack transaction ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            payment_id = str(payment_id)
            if not payment_id or len(payment_id) > 100:
                return Response(
                    {"detail": "Invalid Paystack transaction ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        with transaction.atomic():
            fee = (
                FeePayment.objects.select_for_update()
                .select_related("student__user")
                .filter(
                    transaction_reference=ref,
                    payment_method=FeePayment.PaymentMethod.ONLINE,
                )
                .first()
            )
            if fee is None:
                fee = (
                    FeePayment.objects.select_for_update()
                    .select_related("student__user")
                    .filter(
                        student_id=student_id,
                        academic_year=academic_year,
                        payment_method=FeePayment.PaymentMethod.ONLINE,
                    )
                    .first()
                )
            if fee is None:
                return Response(status=200)

            if fee.student_id != student_id or fee.academic_year != academic_year:
                return Response(
                    {"detail": "Paystack transaction metadata does not match payment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            expected_amount = fee.amount * Decimal("100")
            if Decimal(amount) != expected_amount:
                return Response(
                    {"detail": "Paystack transaction amount does not match payment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if fee.status == FeePayment.Status.APPROVED:
                return Response(status=200)
            if fee.status != FeePayment.Status.PENDING:
                return Response(
                    {"detail": "Payment is not pending approval."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if fee.paystack_payment_id and payment_id and fee.paystack_payment_id != payment_id:
                return Response(
                    {"detail": "Paystack transaction ID does not match payment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            fee.status = FeePayment.Status.APPROVED
            fee.approved_at = timezone.now()
            if payment_id:
                fee.paystack_payment_id = payment_id
            fee.save(update_fields=["status", "approved_at", "paystack_payment_id"])
            notify(
                fee.student.user,
                "Fee Payment Confirmed",
                f"Your {fee.academic_year} department fee payment has been confirmed.",
                "FEE",
            )
            return Response(status=200)


class AdminFeeListView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        qs = FeePayment.objects.all().select_related("student__user").order_by("-created_at")
        s = request.query_params.get("status")
        if s:
            qs = qs.filter(status=s)
        return Response(FeePaymentSerializer(qs, many=True).data)


class AdminApproveFeeView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        action = request.data.get("action")
        with transaction.atomic():
            try:
                fee = FeePayment.objects.select_for_update().get(pk=pk)
            except FeePayment.DoesNotExist:
                return Response({"detail": "Not found."}, status=404)

            if action == "approve":
                if fee.status != FeePayment.Status.PENDING:
                    return Response({"detail": "Only pending fees can be approved."}, status=400)
                fee.status = FeePayment.Status.APPROVED
                fee.approved_at = timezone.now()
                fee.save()
                recipient = fee.student.user
                title = "Fee Payment Approved"
                message = f"Your {fee.academic_year} department fee has been approved."
            elif action == "reject":
                if fee.status != FeePayment.Status.PENDING:
                    return Response({"detail": "Only pending fees can be rejected."}, status=400)
                fee.status = FeePayment.Status.REJECTED
                fee.rejection_reason = request.data.get("reason", "")
                fee.save()
                recipient = fee.student.user
                title = "Fee Payment Rejected"
                message = (
                    f"Your fee payment for {fee.academic_year} was rejected: "
                    f"{fee.rejection_reason}"
                )
            else:
                return Response({"detail": "Invalid action."}, status=400)

        if action == "approve":
            notify(
                recipient,
                title,
                message,
                "FEE",
            )
            return Response({"detail": "Fee approved."})

        notify(recipient, title, message, "FEE")
        return Response({"detail": "Fee rejected."})
