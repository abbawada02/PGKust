from django.contrib import admin
from django.http import Http404
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework_simplejwt.views import TokenRefreshView
from accounts.views import LoginView, LogoutView, RefreshView


def _protected_media_not_found(request, protected_path):
    raise Http404


urlpatterns = [
    path('admin/', admin.site.urls),

    # JWT auth
    path('api/auth/login/',   LoginView.as_view(),        name='token_obtain_pair'),
    path('api/auth/refresh/', RefreshView.as_view(),      name='token_refresh'),
    path('api/auth/logout/',  LogoutView.as_view(),       name='token_blacklist'),

    # App routers
    path('api/accounts/',      include('accounts.urls',      namespace='accounts')),
    path('api/courses/',       include('courses.urls',       namespace='courses')),
    path('api/results/',       include('results.urls',       namespace='results')),
    path('api/fees/',          include('fees.urls',          namespace='fees')),
    path('api/reports/',       include('reports.urls',       namespace='reports')),
    path('api/notifications/', include('notifications.urls', namespace='notifications')),
]

if settings.DEBUG:
    media_prefix = settings.MEDIA_URL.strip("/")
    urlpatterns += [
        path(
            f"{media_prefix}/materials/<path:protected_path>",
            _protected_media_not_found,
        ),
        path(
            f"{media_prefix}/fee_receipts/<path:protected_path>",
            _protected_media_not_found,
        ),
    ]
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
