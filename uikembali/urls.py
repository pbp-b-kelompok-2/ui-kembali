from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.views.static import serve

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("main.urls")),
    path("auth/", include("auth_ssoui.urls")),
    path("katalog/", include("katalog.urls")),
    path("chat/", include("chat.urls")),
    path("forum/", include("forum.urls")),
    path("api/forum/", include("forum.api_urls")),
    path("review-report/", include("review_report.urls")),
    path("api/v1/", include("katalog.api_urls")),
    path("api/v1/auth/", include("auth_ssoui.api_urls")),
    path("api/v1/chat/", include("chat.api_urls", namespace="chat_api")),
    path("api/v1/review-report/", include("review_report.api_urls")),
    path("api-auth/", include("rest_framework.urls")),
]

if settings.SERVE_MEDIA:
    media_prefix = settings.MEDIA_URL.lstrip("/")
    urlpatterns += [
        re_path(
            rf"^{media_prefix}(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT},
        )
    ]
