from django.utils import timezone
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.response import Response

from accounts.permissions import IsAdmin, IsActiveStudent, IsActiveLecturer, IsPGCoordinator
from courses.models import AcademicSession
from notifications.utils import notify
from .models import AnnualProgressReport
from .serializers import APRSerializer, APRUpdateSerializer


class APRListView(APIView):
    """GET: student sees own APRs; admin sees all or filtered."""

    def get(self, request):
        if request.user.is_student:
            qs = AnnualProgressReport.objects.filter(
                student=request.user.student_profile
            ).select_related("session")
        elif request.user.is_admin_user:
            qs = AnnualProgressReport.objects.all().select_related("student__user", "session")
            status_filter = request.query_params.get("status")
            if status_filter:
                qs = qs.filter(status=status_filter)
        else:
            # Supervisor sees supervised students
            qs = AnnualProgressReport.objects.filter(
                student__supervisor=request.user.lecturer_profile
            ).select_related("student__user", "session")
        return Response(APRSerializer(qs, many=True).data)



class APRCreateView(APIView):
    """POST /api/reports/apr/ - PhD student creates a draft APR."""
    permission_classes = [IsActiveStudent]

    def post(self, request):
        profile = request.user.student_profile

        if not profile.is_phd:
            return Response(
                {"detail": "Only PhD students can submit APRs."},
                status=403,
            )

        current_session = (
            AcademicSession.objects
            .filter(is_current=True)
            .order_by("-start_date", "-pk")
            .first()
        )

        if current_session is None:
            return Response(
                {"detail": "No active academic session."},
                status=400,
            )

        # The student may select the current session or the
        # immediately preceding academic session.
        previous_session = (
            AcademicSession.objects
            .filter(start_date__lt=current_session.start_date)
            .order_by("-start_date", "-pk")
            .first()
        )

        requested_session_id = request.data.get("session")

        if requested_session_id is None:
            # Backward compatibility with clients that do not
            # yet send a session ID.
            session = current_session
        else:
            try:
                if isinstance(requested_session_id, (bool, float)):
                    raise ValueError

                requested_session_id = int(requested_session_id)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Choose a valid academic session."},
                    status=400,
                )

            allowed_session_ids = {current_session.pk}

            if previous_session is not None:
                allowed_session_ids.add(previous_session.pk)

            if requested_session_id not in allowed_session_ids:
                return Response(
                    {
                        "detail": (
                            "Choose the current academic session "
                            "or the immediately preceding session."
                        )
                    },
                    status=400,
                )

            session = AcademicSession.objects.get(pk=requested_session_id)
        # Calculate the student's actual year of study
        # for the selected academic session.
        expected_year = (
            session.start_date.year - profile.admission_year + 1
        )

        if expected_year < 1:
            return Response(
                {
                    "detail": (
                        "The selected session is before the student's "
                        "admission year."
                    )
                },
                status=400,
            )

        submitted_year = request.data.get("year_of_study")

        if submitted_year is not None:
            try:
                if isinstance(submitted_year, (bool, float)):
                    raise ValueError

                submitted_year = int(submitted_year)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Enter a valid year of study."},
                    status=400,
                )

            if submitted_year != expected_year:
                return Response(
                    {
                        "detail": (
                            "Year of study does not match the selected "
                            "academic session."
                        )
                    },
                    status=400,
                )
        if AnnualProgressReport.objects.filter(
            student=profile,
            session=session,
        ).exists():
            return Response(
                {"detail": "APR already exists for this session."},
                status=400,
            )

        apr = AnnualProgressReport.objects.create(
            student=profile,
            session=session,
            year_of_study=expected_year,
            research_progress=request.data.get("research_progress", ""),
            training_activities=request.data.get("training_activities", ""),
            publications=request.data.get("publications", ""),
            issues_concerns=request.data.get("issues_concerns", ""),
            next_year_plan=request.data.get("next_year_plan", ""),
            status=AnnualProgressReport.Status.DRAFT,
        )

        return Response(APRSerializer(apr).data, status=201)

class APRDetailView(APIView):
    def get_permissions(self):
        if self.request.method == "PATCH":
            return [IsActiveStudent()]
        return super().get_permissions()

    def get(self, request, pk):
        try:
            apr = AnnualProgressReport.objects.select_related(
                "student__user", "session", "student__supervisor__user"
            ).get(pk=pk)
        except AnnualProgressReport.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)
        # Access control
        if request.user.is_student and apr.student != request.user.student_profile:
            return Response({"detail": "Forbidden."}, status=403)
        if request.user.is_lecturer:
            if apr.student.supervisor != request.user.lecturer_profile:
                return Response({"detail": "Forbidden."}, status=403)
        return Response(APRSerializer(apr).data)

    def patch(self, request, pk):
        """Student updates a draft or rejected APR."""
        try:
            apr = AnnualProgressReport.objects.get(
                pk=pk,
                student=request.user.student_profile
            )
        except AnnualProgressReport.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        if apr.status not in (
            AnnualProgressReport.Status.DRAFT,
            AnnualProgressReport.Status.REJECTED,
        ):
            return Response(
                {"detail": "Only DRAFT or REJECTED APRs can be edited."},
                status=400,
            )

        serializer = APRUpdateSerializer(apr, data=request.data, partial=True)

        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        if apr.status == AnnualProgressReport.Status.REJECTED:
            apr.status = AnnualProgressReport.Status.DRAFT

        serializer.save()

        return Response(APRSerializer(apr).data)


class APRSubmitView(APIView):
    """POST /api/reports/apr/<pk>/submit/  — student submits to supervisor."""
    permission_classes = [IsActiveStudent]

    def post(self, request, pk):
        try:
            apr = AnnualProgressReport.objects.select_related(
                "student__supervisor__user"
            ).get(pk=pk, student=request.user.student_profile)
        except AnnualProgressReport.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        if apr.status != AnnualProgressReport.Status.DRAFT:
            return Response({"detail": "APR must be in DRAFT to submit."}, status=400)

        apr.status = AnnualProgressReport.Status.SUBMITTED
        apr.submitted_at = timezone.now()
        apr.save()

        if apr.student.supervisor:
            notify(
                apr.student.supervisor.user,
                "APR Awaiting Endorsement",
                f"{request.user.get_full_name()} has submitted their APR for your endorsement.",
                "APR",
            )
        return Response({"detail": "APR submitted to supervisor."})


class APRSupervisorEndorseView(APIView):
    """POST /api/reports/apr/<pk>/endorse/  — supervisor endorses."""
    permission_classes = [IsActiveLecturer]

    def post(self, request, pk):
        try:
            apr = AnnualProgressReport.objects.select_related(
                "student__user", "student__supervisor"
            ).get(pk=pk, student__supervisor=request.user.lecturer_profile)
        except AnnualProgressReport.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        if apr.status != AnnualProgressReport.Status.SUBMITTED:
            return Response({"detail": "APR must be SUBMITTED to endorse."}, status=400)

        apr.status = AnnualProgressReport.Status.SUPERVISOR_ENDORSED
        apr.supervisor_comments = request.data.get("comments", "")
        apr.supervisor_endorsed_at = timezone.now()
        apr.save()

        # Notify PG Coordinators
        from accounts.models import AdminProfile
        for admin in AdminProfile.objects.filter(admin_role="PG_COORDINATOR"):
            notify(
                admin.user,
                "APR Endorsed — Awaiting Approval",
                f"APR for {apr.student.user.get_full_name()} has been endorsed by supervisor.",
                "APR",
            )
        return Response({"detail": "APR endorsed."})


class APRCoordinatorApproveView(APIView):
    """POST /api/reports/apr/<pk>/approve/  — PG Coordinator approves."""
    permission_classes = [IsPGCoordinator]

    def post(self, request, pk):
        try:
            apr = AnnualProgressReport.objects.select_related(
                "student__user", "student__supervisor__user"
            ).get(pk=pk)
        except AnnualProgressReport.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        if apr.status != AnnualProgressReport.Status.SUPERVISOR_ENDORSED:
            return Response({"detail": "APR must be SUPERVISOR_ENDORSED."}, status=400)

        action = request.data.get("action")
        if action == "approve":
            apr.status = AnnualProgressReport.Status.COORDINATOR_APPROVED
            apr.coordinator_comments = request.data.get("comments", "")
            apr.coordinator_approved_at = timezone.now()
            apr.coordinator = request.user.admin_profile
            apr.progression_cleared = True
            apr.save()
            notify(apr.student.user, "APR Approved",
                   "Your Annual Progress Report has been approved. You may register for next semester.",
                   "APR")
            if apr.student.supervisor:
                notify(apr.student.supervisor.user, "APR Approved",
                       f"APR for {apr.student.user.get_full_name()} has been approved.",
                       "APR")
            return Response({"detail": "APR approved. Student cleared for next semester."})
        elif action == "reject":
            apr.status = AnnualProgressReport.Status.REJECTED
            apr.coordinator_comments = request.data.get("comments", "")
            apr.save()
            notify(apr.student.user, "APR Not Approved",
                   f"Your APR was not approved: {apr.coordinator_comments}", "APR")
            return Response({"detail": "APR rejected."})
        return Response({"detail": "Invalid action."}, status=400)


class TranscriptView(APIView):
    """GET /api/reports/transcript/  — student downloads their transcript as PDF."""
    permission_classes = [IsActiveStudent]

    def get(self, request):
        try:
            from weasyprint import HTML
        except ImportError:
            return Response({"detail": "PDF generation unavailable."}, status=503)

        from results.models import SemesterResultBatch, SemesterGPA, CumulativeGPA, Result
        from results.serializers import ResultSerializer, SemesterGPASerializer, CumulativeGPASerializer
        from django.template.loader import render_to_string

        profile = request.user.student_profile
        results = Result.objects.filter(
            enrollment__student=profile,
            batch__status=SemesterResultBatch.Status.APPROVED,
        ).select_related("enrollment__allocation__course", "batch__session")

        try:
            cgpa = CumulativeGPA.objects.get(student=profile)
        except CumulativeGPA.DoesNotExist:
            cgpa = None

        html_string = render_to_string("reports/transcript.html", {
            "student": profile,
            "results": results,
            "cgpa": cgpa,
        })
        pdf = HTML(string=html_string).write_pdf()
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="transcript_{profile.matric_number}.pdf"'
        return response
