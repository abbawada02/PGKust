from .settings import *


DEBUG = True
SECURE_SSL_REDIRECT = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PAYSTACK_SECRET_KEY = "test-paystack-secret"
