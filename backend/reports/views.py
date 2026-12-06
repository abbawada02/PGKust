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
    """POST /api/reports/apr/  — PhD student creates a draft APR."""
    permission_classes = [IsActiveStudent]

    def post(self, request):
        profile = request.user.student_profile
        if not profile.is_phd:
            return Response({"detail": "Only PhD students can submit APRs."}, status=403)

        current_session = AcademicSession.objects.filter(
            is_current=True
        ).order_by("-start_date", "-pk").first()
        if current_session is None:
            return Response({"detail": "No active academic session."}, status=400)

        previous_session = AcademicSession.objects.filter(
            start_date__lt=current_session.start_date
        ).order_by("-start_date", "-pk").first()
        data = request.data.copy()
        if "session" in data:
            session_id = data.get("session")
            if isinstance(session_id, bool) or not isinstance(session_id, (int, str)):
                return Response({"detail": "Invalid academic session."}, status=400)
            try:
                session_id = int(session_id)
            except (TypeError, ValueError, OverflowError):
                return Response({"detail": "Invalid academic session."}, status=400)

            if session_id == current_session.pk:
                session = current_session
            elif previous_session is not None and session_id == previous_session.pk:
                session = previous_session
            else:
                return Response(
                    {"detail": "APR can only be created for the current or immediately preceding academic session."},
                    status=400,
                )
        else:
            session = current_session

        if session.start_date.year < profile.admission_year:
            return Response(
                {"detail": "APR session cannot be earlier than the student's admission year."},
                status=400,
            )

        year_of_study = session.start_date.year - profile.admission_year + 1
        if "year_of_study" in data:
            supplied_year = data.get("year_of_study")
            if isinstance(supplied_year, bool) or not isinstance(supplied_year, (int, str)):
                return Response({"detail": "Invalid year of study."}, status=400)
            try:
                supplied_year = int(supplied_year)
            except (TypeError, ValueError, OverflowError):
                return Response({"detail": "Invalid year of study."}, status=400)
            if supplied_year != year_of_study:
                return Response(
                    {"detail": "Year of study does not match the selected academic session."},
                    status=400,
                )

        if AnnualProgressReport.objects.filter(student=profile, session=session).exists():
            return Response({"detail": "APR already exists for this session."}, status=400)

        apr = AnnualProgressReport.objects.create(
            student=profile,
            session=session,
            year_of_study=year_of_study,
            research_progress=data.get("research_progress", ""),
            training_activities=data.get("training_activities", ""),
            publications=data.get("publications", ""),
            issues_concerns=data.get("issues_concerns", ""),
            next_year_plan=data.get("next_year_plan", ""),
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
            apr = AnnualProgressReport.objects.get(pk=pk, student=request.user.student_profile)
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

        if apr.status == AnnualProgressReport.Status.REJECTED and serializer.validated_data:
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
        from results.models import SemesterResultBatch, SemesterGPA, CumulativeGPA, Result
        from results.serializers import ResultSerializer, SemesterGPASerializer, CumulativeGPASerializer
        from django.template.loader import render_to_string

        profile = request.user.student_profile
        results = Result.objects.filter(
            enrollment__student=profile,
            batch__status=SemesterResultBatch.Status.APPROVED,
        ).select_related(
            "enrollment__allocation__course", "batch__session"
        ).order_by(
            "batch__session__start_date",
            "batch__session__name",
            "batch__semester",
            "enrollment__allocation__course__code",
        )

        semester_gpas = SemesterGPA.objects.filter(
            student=profile
        ).select_related("session")
        semester_gpas_by_key = {
            (gpa.session_id, gpa.semester): gpa for gpa in semester_gpas
        }
        semesters = []
        semesters_by_key = {}
        for result in results:
            semester_key = (result.batch.session_id, result.batch.semester)
            semester = semesters_by_key.get(semester_key)
            if semester is None:
                semester = {
                    "session": result.batch.session,
                    "semester": result.batch.semester,
                    "results": [],
                    "gpa": semester_gpas_by_key.get(semester_key),
                }
                semesters_by_key[semester_key] = semester
                semesters.append(semester)
            semester["results"].append(result)

        try:
            cgpa = CumulativeGPA.objects.get(student=profile)
        except CumulativeGPA.DoesNotExist:
            cgpa = None

        generated_at = timezone.now()
        html_string = render_to_string("reports/transcript.html", {
            "student": profile,
            "results": results,
            "semesters": semesters,
            "cgpa": cgpa,
            "generated_at": generated_at,
        })
        try:
            from weasyprint import HTML
            pdf = HTML(string=html_string).write_pdf()
        except (ImportError, OSError):
            return Response({"detail": "PDF generation unavailable."}, status=503)

        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="transcript_{profile.matric_number}.pdf"'
        return response
