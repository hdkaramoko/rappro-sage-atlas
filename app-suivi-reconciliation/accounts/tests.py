"""Non-régression de l'authentification et de l'expiration des sessions."""

from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import User


@override_settings(SESSION_IDLE_TIMEOUT_SECONDS=1800, SESSION_COOKIE_AGE=1800)
class SessionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user(username="session-user", password="test-password")

    def setUp(self):
        self.response = self.client.post(
            reverse("login"),
            {"username": "session-user", "password": "test-password"},
        )

    def test_login_uses_browser_session_cookie(self):
        self.assertRedirects(self.response, reverse("dashboard:index"))
        self.assertEqual(settings.SESSION_COOKIE_AGE, 1800)
        self.assertIs(settings.SESSION_SAVE_EVERY_REQUEST, False)
        self.assertIs(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE, True)
        cookie = self.response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertEqual(cookie["expires"], "")
        self.assertEqual(cookie["max-age"], "")

    def test_requests_renew_session_and_inactivity_redirects_to_login(self):
        session_key = self.client.session.session_key
        initial_expiry = Session.objects.get(session_key=session_key).expire_date
        renewed_at = initial_expiry - timedelta(seconds=1)
        protected_url = reverse("dashboard:index")

        with patch("django.utils.timezone.now", return_value=renewed_at):
            response = self.client.get(protected_url)
        self.assertEqual(response.status_code, 200)
        renewed_expiry = Session.objects.get(session_key=session_key).expire_date
        self.assertEqual(renewed_expiry, renewed_at + timedelta(seconds=1800))

        with patch("django.utils.timezone.now", return_value=initial_expiry + timedelta(seconds=1)):
            response = self.client.get(protected_url)
        self.assertEqual(response.status_code, 200)
        final_expiry = Session.objects.get(session_key=session_key).expire_date

        with patch("django.utils.timezone.now", return_value=final_expiry + timedelta(seconds=1)):
            response = self.client.get(protected_url)
        self.assertRedirects(
            response, f"{reverse('login')}?next={protected_url}", fetch_redirect_response=False
        )

    def test_logout_invalidates_session(self):
        session_key = self.client.session.session_key
        response = self.client.post(reverse("logout"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Session.objects.filter(session_key=session_key).exists())
        protected_url = reverse("dashboard:index")
        self.assertRedirects(
            self.client.get(protected_url),
            f"{reverse('login')}?next={protected_url}",
            fetch_redirect_response=False,
        )

    def test_polling_and_incidental_session_saves_never_extend_expiry(self):
        key = self.client.session.session_key
        initial = Session.objects.get(session_key=key).expire_date
        later = initial - timedelta(seconds=100)
        with patch("django.utils.timezone.now", return_value=later):
            for url, headers in (
                (reverse("session-status"), {}),
                (reverse("session-login-state"), {}),
                (reverse("dashboard:index") + "?_session_poll=1", {}),
                (reverse("dashboard:index"), {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}),
                (reverse("dashboard:index"), {"HTTP_SEC_FETCH_DEST": "empty"}),
            ):
                self.assertEqual(self.client.get(url, **headers).status_code, 200)
                self.assertEqual(Session.objects.get(session_key=key).expire_date, initial)
            store = self.client.session
            store["incidental-message"] = "test"
            store.save()
        self.assertEqual(Session.objects.get(session_key=key).expire_date, initial)

    def test_renewal_is_shared_between_tabs_and_expired_sessions_cannot_revive(self):
        tab = Client()
        tab.cookies = self.client.cookies.copy()
        key = self.client.session.session_key
        initial = Session.objects.get(session_key=key).expire_date
        with patch("django.utils.timezone.now", return_value=initial - timedelta(seconds=1)):
            payload = self.client.post(reverse("session-renew")).json()
            self.assertEqual(tab.get(reverse("session-status")).json()["expiresAt"], payload["expiresAt"])
        deadline = Session.objects.get(session_key=key).expire_date
        with patch("django.utils.timezone.now", return_value=deadline):
            self.assertEqual(tab.get(reverse("session-status")).status_code, 401)
            self.assertEqual(self.client.post(reverse("session-renew")).status_code, 401)
        self.assertEqual(Session.objects.get(session_key=key).expire_date, deadline)

    def test_logout_in_one_tab_invalidates_the_other(self):
        tab = Client()
        tab.cookies = self.client.cookies.copy()
        self.assertEqual(self.client.post(reverse("session-logout")).status_code, 200)
        self.assertEqual(tab.get(reverse("session-status")).status_code, 401)
        self.assertEqual(tab.post(reverse("session-renew")).status_code, 401)

    def test_stale_tab_cannot_renew_or_logout_a_replaced_session(self):
        old_scope = self.client.get(reverse("session-status")).json()["scope"]
        self.client.post(reverse("logout"))
        self.client.force_login(User.objects.get(username="session-user"))
        key = self.client.session.session_key
        deadline = Session.objects.get(session_key=key).expire_date
        for endpoint in ("session-status", "session-renew", "session-logout"):
            method = self.client.get if endpoint == "session-status" else self.client.post
            response = method(reverse(endpoint), HTTP_X_SESSION_SCOPE=old_scope)
            self.assertEqual(response.status_code, 409)
        self.assertEqual(Session.objects.get(session_key=key).expire_date, deadline)

    def test_backend_save_cannot_undo_renewal_or_recreate_logout(self):
        from .session_backend import SessionStore
        from django.contrib.sessions.backends.base import UpdateError
        key = self.client.session.session_key
        slow_request = SessionStore(key)
        slow_request["test"] = "old request"
        before = Session.objects.get(session_key=key).expire_date
        with patch("django.utils.timezone.now", return_value=before - timedelta(seconds=1)):
            self.client.post(reverse("session-renew"))
            renewed = Session.objects.get(session_key=key).expire_date
            slow_request.save()
            self.assertEqual(Session.objects.get(session_key=key).expire_date, renewed)
            self.client.post(reverse("session-logout"))
            with self.assertRaises(UpdateError):
                slow_request.save()
        self.assertFalse(Session.objects.filter(session_key=key).exists())

    @override_settings(SESSION_IDLE_TIMEOUT_SECONDS=10)
    def test_configured_duration_is_used(self):
        now = timezone.now()
        Session.objects.filter(session_key=self.client.session.session_key).update(expire_date=now + timedelta(seconds=2))
        with patch("django.utils.timezone.now", return_value=now):
            response = self.client.post(reverse("session-renew"))
        self.assertEqual(response.json()["expiresAt"], (now + timedelta(seconds=10)).timestamp())


class SessionCsrfTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="csrf-user", password="test-password")

    def test_csrf_required_for_renewal_and_logout_and_get_never_renews(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        token = client.get(reverse("session-status")).json()["csrfToken"]
        self.assertEqual(client.post(reverse("session-renew")).status_code, 403)
        self.assertEqual(client.post(reverse("session-logout")).status_code, 403)
        self.assertEqual(client.get(reverse("session-renew")).status_code, 405)
        self.assertEqual(client.post(reverse("session-renew"), HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertEqual(client.post(reverse("session-logout"), HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_login_form_rotated_in_another_tab_is_rejected_then_recoverable(self):
        client = Client(enforce_csrf_checks=True)
        old = client.get(reverse("session-login-state")).json()["csrfToken"]
        self.assertEqual(client.post(reverse("login"), {"username": "csrf-user", "password": "test-password",
                                                       "csrfmiddlewaretoken": old}).status_code, 302)
        # A stale POST is still rejected, with a usable form rather than a raw error.
        response = client.post(reverse("login"), {"username": "csrf-user", "password": "test-password",
                                                 "csrfmiddlewaretoken": old})
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "autre onglet", status_code=403)
        self.assertNotContains(response, "test-password", status_code=403)
        state = client.get(reverse("session-login-state")).json()
        self.assertTrue(state["authenticated"])
        self.assertNotEqual(state["csrfToken"], old)
        self.assertRedirects(client.get(reverse("login")), reverse("dashboard:index"))

    def test_foreign_origin_and_expired_renewal_stay_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        token = client.get(reverse("session-status")).json()["csrfToken"]
        self.assertEqual(client.post(reverse("session-renew"), HTTP_X_CSRFTOKEN=token,
                                     HTTP_ORIGIN="https://untrusted.invalid").status_code, 403)
        Session.objects.filter(session_key=client.session.session_key).update(expire_date=timezone.now() - timedelta(seconds=1))
        self.assertEqual(client.post(reverse("session-renew"), HTTP_X_CSRFTOKEN=token).status_code, 401)

    def test_bad_origin_on_login_does_not_get_treated_as_an_old_form(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get(reverse("session-login-state")).json()["csrfToken"]
        response = client.post(reverse("login"), {"username": "csrf-user", "password": "test-password",
            "csrfmiddlewaretoken": token}, HTTP_ORIGIN="https://untrusted.invalid")
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, "Ce formulaire de connexion", status_code=403)
