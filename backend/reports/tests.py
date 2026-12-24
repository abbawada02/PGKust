import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from reports.views import TranscriptView
from results.models import CumulativeGPA, SemesterGPA


class TranscriptPDFErrorHandlingTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.request = self.factory.get("/api/reports/transcript/")
        self.request.user = SimpleNamespace(
            student_profile=SimpleNamespace(matric_number="MSC-TEST-001")
        )

        self.addCleanup(patch.stopall)

        results_queryset = Mock()
        results_queryset.select_related.return_value = results_queryset
        results_queryset.order_by.return_value = []

        patch(
            "results.models.Result.objects.filter",
            return_value=results_queryset,
        ).start()

        semester_gpas_queryset = Mock()
        semester_gpas_queryset.select_related.return_value = []

        patch(
            "results.models.SemesterGPA.objects.filter",
            return_value=semester_gpas_queryset,
        ).start()
        patch(
            "results.models.CumulativeGPA.objects.get",
            side_effect=CumulativeGPA.DoesNotExist,
        ).start()
        patch(
            "django.template.loader.render_to_string",
            return_value="<html><body>Test transcript</body></html>",
        ).start()

    def test_missing_weasyprint_returns_503(self):
        original_import = __import__

        def import_without_weasyprint(name, *args, **kwargs):
            if name == "weasyprint":
                raise ImportError("WeasyPrint is not installed")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_weasyprint):
            response = TranscriptView().get(self.request)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data,
            {"detail": "PDF generation unavailable."},
        )

    def test_native_library_import_error_returns_503(self):
        original_import = __import__

        def import_with_native_error(name, *args, **kwargs):
            if name == "weasyprint":
                raise OSError("Native library unavailable")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_with_native_error):
            response = TranscriptView().get(self.request)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data,
            {"detail": "PDF generation unavailable."},
        )

    def test_pdf_generation_errors_return_503(self):
        for error in (ImportError, OSError):
            with self.subTest(error=error.__name__):
                weasyprint = ModuleType("weasyprint")
                html = Mock()
                html.write_pdf.side_effect = error("PDF generation failed")
                weasyprint.HTML = Mock(return_value=html)

                with patch.dict(sys.modules, {"weasyprint": weasyprint}):
                    response = TranscriptView().get(self.request)

                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.data,
                    {"detail": "PDF generation unavailable."},
                )

    def test_successful_pdf_generation_returns_download(self):
        pdf_content = b"%PDF-1.4 test transcript"

        weasyprint = ModuleType("weasyprint")
        html = Mock()
        html.write_pdf.return_value = pdf_content
        weasyprint.HTML = Mock(return_value=html)

        with patch.dict(sys.modules, {"weasyprint": weasyprint}):
            response = TranscriptView().get(self.request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="transcript_MSC-TEST-001.pdf"',
        )
        self.assertEqual(response.content, pdf_content)

    def test_transcript_groups_results_by_semester_and_passes_template_context(self):
        from types import SimpleNamespace

        session_one = SimpleNamespace(
            id=1,
            start_date="2025-01-01",
            name="2024/2025",
        )
        session_two = SimpleNamespace(
            id=2,
            start_date="2025-09-01",
            name="2025/2026",
        )

        semester_gpa_one = SimpleNamespace(
            session_id=1,
            semester="FIRST",
            gpa=3.75,
        )
        semester_gpa_two = SimpleNamespace(
            session_id=2,
            semester="SECOND",
            gpa=4.00,
        )

        result_one = SimpleNamespace(
            batch=SimpleNamespace(
                session_id=1,
                session=session_one,
                semester="FIRST",
            )
        )
        result_two = SimpleNamespace(
            batch=SimpleNamespace(
                session_id=2,
                session=session_two,
                semester="SECOND",
            )
        )

        results_queryset = Mock()
        results_queryset.select_related.return_value = results_queryset
        results_queryset.order_by.return_value = [result_one, result_two]

        semester_gpas_queryset = Mock()
        semester_gpas_queryset.select_related.return_value = [
            semester_gpa_one,
            semester_gpa_two,
        ]

        with (
            patch(
                "results.models.Result.objects.filter",
                return_value=results_queryset,
            ),
            patch(
                "results.models.SemesterGPA.objects.filter",
                return_value=semester_gpas_queryset,
            ),
            patch(
                "results.models.CumulativeGPA.objects.get",
                side_effect=CumulativeGPA.DoesNotExist,
            ),
            patch(
                "django.template.loader.render_to_string",
                return_value="<html>Transcript</html>",
            ) as render_mock,
        ):
            weasyprint = ModuleType("weasyprint")
            html = Mock()
            html.write_pdf.return_value = b"%PDF-test"
            weasyprint.HTML = Mock(return_value=html)

            with patch.dict(sys.modules, {"weasyprint": weasyprint}):
                response = TranscriptView().get(self.request)

        self.assertEqual(response.status_code, 200)

        template_context = render_mock.call_args.args[1]
        semesters = template_context["semesters"]

        self.assertEqual(len(semesters), 2)
        self.assertEqual(semesters[0]["semester"], "FIRST")
        self.assertEqual(semesters[0]["gpa"], semester_gpa_one)
        self.assertEqual(semesters[0]["results"], [result_one])
        self.assertEqual(semesters[1]["semester"], "SECOND")
        self.assertEqual(semesters[1]["gpa"], semester_gpa_two)
        self.assertEqual(semesters[1]["results"], [result_two])
        self.assertIn("generated_at", template_context)
        self.assertEqual(template_context["student"], self.request.user.student_profile)
