from rest_framework import status
from rest_framework.response import Response


def error_response(
    errors,
    status_code=status.HTTP_400_BAD_REQUEST,
):
    """Return API errors in the standard response format."""
    return Response(
        {
            "success": False,
            "status_code": status_code,
            "errors": errors,
        },
        status=status_code,
    )