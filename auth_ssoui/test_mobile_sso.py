import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import MobileAuthCode, Profile


class MobileSsoFlowTests(TestCase):
    def setUp(self):
        self.state = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(48)
        self.challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(self.verifier.encode("ascii")).digest(),
            )
            .rstrip(b"=")
            .decode("ascii")
        )

    @patch("auth_ssoui.views.get_cas_client")
    def test_start_menyimpan_state_pkce_dan_mengarahkan_ke_cas(self, get_cas_client):
        cas_client = Mock()
        cas_client.get_login_url.return_value = "https://sso.example/cas/login"
        get_cas_client.return_value = cas_client

        response = self.client.get(
            reverse("auth_ssoui:mobile_start"),
            {
                "state": self.state,
                "code_challenge": self.challenge,
                "code_challenge_method": "S256",
            },
        )

        self.assertRedirects(
            response,
            "https://sso.example/cas/login",
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.session["mobile_sso_attempt"]["code_challenge"],
            self.challenge,
        )

    def test_start_menolak_state_dan_challenge_yang_invalid(self):
        response = self.client.get(
            reverse("auth_ssoui:mobile_start"),
            {"state": "short", "code_challenge": "invalid"},
        )
        self.assertEqual(response.status_code, 400)

    @override_settings(MOBILE_AUTH_REDIRECT_URI="uikembali://auth/callback")
    @patch("auth_ssoui.views.authenticate_cas")
    @patch("auth_ssoui.views.get_cas_client")
    def test_callback_memverifikasi_cas_dan_menerbitkan_code_terikat_pkce(
        self,
        get_cas_client,
        authenticate_cas,
    ):
        session = self.client.session
        session["mobile_sso_attempt"] = {
            "state": self.state,
            "code_challenge": self.challenge,
            "created_at": time.time(),
        }
        session.save()
        authenticate_cas.return_value = {
            "username": "mobile-sso-user",
            "attributes": {
                "nama": "Pengguna Mobile",
                "faculty": "Fakultas SSO",
                "npm": "22123456",
            },
        }

        response = self.client.get(
            reverse("auth_ssoui:mobile_callback"),
            {"ticket": "ST-test-ticket"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("uikembali://auth/callback?"))
        params = parse_qs(urlparse(response["Location"]).query)
        self.assertEqual(params["state"], [self.state])
        self.assertIn("code", params)
        user = get_user_model().objects.get(username="mobile-sso-user")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(Profile.objects.get(user=user).nama, "Pengguna Mobile")
        stored_code = MobileAuthCode.objects.get(user=user)
        raw_code = params["code"][0]
        self.assertEqual(
            stored_code.code_hash,
            hashlib.sha256(raw_code.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(stored_code.code_challenge, self.challenge)

