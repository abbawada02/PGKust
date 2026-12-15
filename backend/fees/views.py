import hashlib
import hmac
import json
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework.parsers import MultiPartParser, FormParser

from accounts.permissions import IsAdmin, IsActiveStudent
from notifications.utils import notify
from .models import FeePayment
from .serializers import FeePaymentSerializer


def _current_academic_year():
    """Returns the academic year identifier that fee payments are tracked against.

    This must match `courses.models.AcademicSession.name` for the session that is
    currently active, since course allocations/enrollments/materials access are
    all keyed off that session's name (see MaterialListView and accounts.mixins).
    Falls back to a calendar-derived value only if no session has been configured
    yet, so the fee module still works before an admin sets one up.
    """
    from courses.models import AcademicSession
    current = AcademicSession.objects.filter(is_current=True).first()
    if current:
        return current.name

    from datetime import date
    y = date.today().year
    # Academic year starts September
    if date.today().month >= 9:
        return f"{y}/{y+1}"
    return f"{y-1}/{y}"


class FeeStatusView(APIView):
    """GET /api/fees/status/  — student checks their fee status for current year."""
    permission_classes = [IsActiveStudent]

    def get(self, request):
        year = _current_academic_year()
        try:
            fee = FeePayment.objects.get(
                student=request.user.student_profile, academic_year=year
            )
            return Response(FeePaymentSerializer(fee).data)
        except FeePayment.DoesNotExist:
            return Response({"academic_year": year, "status": "NOT_PAID"})


class ManualPaymentView(APIView):
    """POST /api/fees/pay/manual/ — student uploads receipt."""
    permission_classes = [IsActiveStudent]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        from courses.models import AcademicSession

        session = AcademicSession.objects.filter(is_current=True).first()
        if session is None:
            return Response(
                {"detail": "No current academic session is configured."},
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
                status=400,
            )

        receipt = request.FILES.get("receipt")
        if not receipt:
            return Response({"detail": "Receipt file is required."}, status=400)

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
    """POST /api/fees/pay/online/initialize/ — returns Paystack authorization URL."""
    permission_classes = [IsActiveStudent]

    def post(self, request):
        import requests as http_req
        from courses.models import AcademicSession

        secret_key = settings.PAYSTACK_SECRET_KEY
        if not isinstance(secret_key, str) or not secret_key.strip():
            return Response(
                {"detail": "Online payments are temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        student = request.user.student_profile
        session = AcademicSession.objects.filter(is_current=True).first()

        if session is None:
            return Response(
                {"detail": "No current academic session is configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        year = session.name

        existing = FeePayment.objects.filter(
            student=student,
            academic_year=year,
        ).first()

        if existing:
            if existing.status == FeePayment.Status.APPROVED:
                return Response(
                    {"detail": "Fee already paid for this year."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if (
                existing.payment_method != FeePayment.PaymentMethod.ONLINE
                or existing.status != FeePayment.Status.PENDING
            ):
                return Response(
                    {"detail": "An existing payment must be resolved before starting an online payment."},
                    status=status.HTTP_409_CONFLICT,
                )

        amount = session.department_fee
        amount_kobo = int(amount * Decimal("100"))

        payload = {
            "email": request.user.email,
            "amount": amount_kobo,
            "metadata": {
                "student_id": student.id,
                "academic_year": year,
            },
        }

        headers = {"Authorization": f"Bearer {secret_key}"}

        try:
            resp = http_req.post(
                "https://api.paystack.co/transaction/initialize",
                json=payload,
                headers=headers,
                timeout=15,
            )
            data = resp.json()
        except (http_req.exceptions.RequestException, ValueError):
            return Response(
                {"detail": "Unable to contact Paystack. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if not isinstance(data, dict) or not data.get("status"):
            return Response(
                {"detail": "Paystack initialization failed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        payment_data = data.get("data")
        if not isinstance(payment_data, dict):
            return Response(
                {"detail": "Paystack returned an invalid response."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        reference = payment_data.get("reference")
        authorization_url = payment_data.get("authorization_url")

        if (
            not isinstance(reference, str)
            or not reference.strip()
            or not isinstance(authorization_url, str)
            or not authorization_url.strip()
        ):
            return Response(
                {"detail": "Paystack returned an incomplete response."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        try:
            with transaction.atomic():
                # Serialize online initialization attempts for this student.
                type(student).objects.select_for_update().get(pk=student.pk)

                fee = FeePayment.objects.select_for_update().filter(
                    student=student,
                    academic_year=year,
                ).first()

                if fee:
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
                            {"detail": "An existing payment must be resolved before starting an online payment."},
                            status=status.HTTP_409_CONFLICT,
                        )

                    fee.transaction_reference = reference
                    fee.amount = amount
                    fee.save(update_fields=["transaction_reference", "amount"])
                else:
                    FeePayment.objects.create(
                        student=student,
                        academic_year=year,
                        payment_method=FeePayment.PaymentMethod.ONLINE,
                        status=FeePayment.Status.PENDING,
                        transaction_reference=reference,
                        amount=amount,
                    )

        except IntegrityError:
            return Response(
                {"detail": "A payment record already exists. Please refresh and try again."},
                status=status.HTTP_409_CONFLICT,
            )

        return Response({
            "authorization_url": authorization_url,
            "reference": reference,
        })

@method_decorator(csrf_exempt, name="dispatch")
class PaystackWebhookView(APIView):
    """POST /api/fees/webhook/paystack/ — Paystack server-to-server webhook."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        secret_key = settings.PAYSTACK_SECRET_KEY

        if not isinstance(secret_key, str) or not secret_key.strip():
            return Response(
                {"detail": "Paystack webhook is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        signature = request.headers.get("X-Paystack-Signature", "")
        body = request.body

        if (
            not isinstance(signature, str)
            or len(signature) != 128
        ):
            return Response(
                {"detail": "Invalid Paystack signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            bytes.fromhex(signature)
        except ValueError:
            return Response(
                {"detail": "Invalid Paystack signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expected = hmac.new(
            secret_key.encode("utf-8"),
            body,
            hashlib.sha512,
        ).hexdigest()

        if not hmac.compare_digest(signature.lower(), expected):
            return Response(
                {"detail": "Invalid Paystack signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            payload = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return Response(
                {"detail": "Invalid webhook payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(payload, dict):
            return Response(
                {"detail": "Invalid webhook payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event = payload.get("event")

        if event != "charge.success":
            return Response(status=status.HTTP_200_OK)

        data = payload.get("data")

        if not isinstance(data, dict):
            return Response(
                {"detail": "Invalid transaction data."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reference = data.get("reference")
        amount = data.get("amount")
        currency = data.get("currency")
        payment_status = data.get("status")
        metadata = data.get("metadata")

        if (
            not isinstance(reference, str)
            or not reference.strip()
            or len(reference) > 100
        ):
            return Response(
                {"detail": "Invalid transaction reference."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount <= 0
        ):
            return Response(
                {"detail": "Invalid transaction amount."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if currency != "NGN" or payment_status != "success":
            return Response(
                {"detail": "Transaction currency or status is invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(metadata, dict):
            return Response(
                {"detail": "Invalid transaction metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student_id = metadata.get("student_id")
        academic_year = metadata.get("academic_year")

        if (
            isinstance(student_id, bool)
            or not (
                isinstance(student_id, int)
                or (
                    isinstance(student_id, str)
                    and student_id.isdigit()
                )
            )
        ):
            return Response(
                {"detail": "Invalid student metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student_id = int(student_id)

        if student_id <= 0:
            return Response(
                {"detail": "Invalid student metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            not isinstance(academic_year, str)
            or not academic_year.strip()
            or len(academic_year) > 20
        ):
            return Response(
                {"detail": "Invalid academic year metadata."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payment_id = data.get("id")

        if payment_id is not None:
            if (
                isinstance(payment_id, bool)
                or not isinstance(payment_id, (int, str))
                or not str(payment_id).strip()
                or len(str(payment_id)) > 100
            ):
                return Response(
                    {"detail": "Invalid Paystack transaction ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            payment_id = str(payment_id)

        try:
            with transaction.atomic():
                fee = (
                    FeePayment.objects
                    .select_for_update()
                    .select_related("student__user")
                    .filter(
                        transaction_reference=reference,
                        payment_method=FeePayment.PaymentMethod.ONLINE,
                    )
                    .first()
                )

                if fee is None:
                    return Response(
                        {"detail": "No matching online payment found."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if (
                    fee.student_id != student_id
                    or fee.academic_year != academic_year
                ):
                    return Response(
                        {"detail": "Transaction metadata does not match the payment."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                expected_amount = int(fee.amount * Decimal("100"))

                if amount != expected_amount:
                    return Response(
                        {"detail": "Transaction amount does not match the official fee."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if fee.status == FeePayment.Status.APPROVED:
                    if (
                        fee.paystack_payment_id
                        and payment_id
                        and fee.paystack_payment_id != payment_id
                    ):
                        return Response(
                            {"detail": "Transaction ID does not match the approved payment."},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                    # Duplicate webhook delivery: already processed.
                    return Response(status=status.HTTP_200_OK)

                if fee.status != FeePayment.Status.PENDING:
                    return Response(
                        {"detail": "This payment is not pending approval."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                fee.status = FeePayment.Status.APPROVED
                fee.approved_at = timezone.now()

                update_fields = ["status", "approved_at"]

                if payment_id:
                    fee.paystack_payment_id = payment_id
                    update_fields.append("paystack_payment_id")

                fee.save(update_fields=update_fields)

                transaction.on_commit(
                    lambda: notify(
                        fee.student.user,
                        "Fee Payment Confirmed",
                        f"Your {fee.academic_year} department fee payment has been confirmed.",
                        "FEE",
                    ),
                    robust=True,
                )

        except Exception:
            return Response(
                {"detail": "Unable to process the payment notification."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(status=status.HTTP_200_OK)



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
        try:
            fee = FeePayment.objects.select_related("student__user").get(pk=pk)
        except FeePayment.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        action = request.data.get("action")
        if action == "approve":
            fee.status = FeePayment.Status.APPROVED
            fee.approved_at = timezone.now()
            fee.save()
            notify(
                fee.student.user,
                "Fee Payment Approved",
                f"Your {fee.academic_year} department fee has been approved.",
                "FEE",
            )
            return Response({"detail": "Fee approved."})
        elif action == "reject":
            fee.status = FeePayment.Status.REJECTED
            fee.rejection_reason = request.data.get("reason", "")
            fee.save()
            notify(
                fee.student.user,
                "Fee Payment Rejected",
                f"Your fee payment for {fee.academic_year} was rejected: {fee.rejection_reason}",
                "FEE",
            )
            return Response({"detail": "Fee rejected."})
        return Response({"detail": "Invalid action."}, status=400)
