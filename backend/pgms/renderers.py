from collections.abc import Mapping

from rest_framework.renderers import JSONRenderer


class ErrorEnvelopeJSONRenderer(JSONRenderer):
    def render(self, data, accepted_media_type=None, renderer_context=None):
        response = (renderer_context or {}).get("response")
        if response is not None and response.status_code >= 400:
            status_code = response.status_code
            if not (
                isinstance(data, Mapping)
                and data.get("success") is False
                and data.get("status_code") == status_code
                and "errors" in data
            ):
                errors = data
                if (
                    isinstance(data, Mapping)
                    and data.get("success") is False
                    and "errors" in data
                ):
                    errors = data["errors"]
                data = {
                    "success": False,
                    "status_code": status_code,
                    "errors": errors,
                }

        return super().render(data, accepted_media_type, renderer_context)
