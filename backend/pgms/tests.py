import json

from django.test import SimpleTestCase
from rest_framework.response import Response

from .renderers import ErrorEnvelopeJSONRenderer


class ErrorEnvelopeJSONRendererTests(SimpleTestCase):
    def setUp(self):
        self.renderer = ErrorEnvelopeJSONRenderer()

    def render_response(self, response):
        content = self.renderer.render(
            response.data,
            renderer_context={"response": response},
        )
        return json.loads(content)

    def test_normalizes_incomplete_legacy_error_envelope(self):
        response = Response(
            {"success": False, "errors": {"email": ["Invalid email address."]}},
            status=400,
        )

        self.assertEqual(
            self.render_response(response),
            {
                "success": False,
                "status_code": 400,
                "errors": {"email": ["Invalid email address."]},
            },
        )

    def test_preserves_success_response_body(self):
        response = Response({"detail": "Saved."}, status=200)

        self.assertEqual(
            self.render_response(response),
            {"detail": "Saved."},
        )
