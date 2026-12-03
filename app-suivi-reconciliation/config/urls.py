"""Routage principal de l'application."""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.staticfiles.views import serve
from django.urls import include, path, re_path
from . import settings
from maintenance.views import access as maintenance_access
from maintenance.views import liveness
from accounts import session_views


urlpatterns = [
    path("session/statut/", session_views.status, name="session-status"),
    path("session/prolonger/", session_views.renew, name="session-renew"),
    path("session/deconnexion/", session_views.sign_out, name="session-logout"),
    path("session/connexion/", session_views.login_state, name="session-login-state"),
    path("health/live/", liveness, name="maintenance-liveness"),
    path("maintenance/access/", maintenance_access, name="maintenance-access"),
    path("imports/", include("imports_app.urls")),
    path("admin/", admin.site.urls),
    path(
        "connexion/",
        auth_views.LoginView.as_view(template_name="registration/login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("deconnexion/", auth_views.LogoutView.as_view(next_page="../connexion/"), name="logout"),
    path("", include("dashboard.urls")),
    path("projets/", include("projects.urls")),
    path("rapprochements/", include("reconciliation.urls")),
]

if settings.DEBUG:
    urlpatterns += [
        re_path(r"^static/(?P<path>.*)$", serve),
    ]
