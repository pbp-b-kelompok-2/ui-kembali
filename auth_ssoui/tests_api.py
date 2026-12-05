from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework.authtoken.models import Token
from datetime import timedelta
import base64
import hashlib
import secrets

from .models import MobileAuthCode, Profile


User = get_user_model()


class ProfileAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="api-user", password="test-pass")
        self.other_user = User.objects.create_user(
            username="other-user", password="test-pass",
        )
        self.profile = Profile.objects.create(
            user=self.user,
            nama="Nama dari SSO",
            peran="Mahasiswa",
            faculty="Fakultas SSO",
            angkatan="2023",
        )
        self.other_profile = Profile.objects.create(
            user=self.other_user,
            nama="Pengguna Lain",
            faculty="Fakultas Lain",
            angkatan="2022",
            is_complete=True,
        )
        self.detail_url = reverse("auth_api:profile-detail")
        self.edit_url = reverse("auth_api:profile-edit")
        self.complete_url = reverse("auth_api:profile-complete")

    def test_semua_endpoint_menolak_pengguna_anonymous(self):
        for url, method, data in (
            (self.detail_url, "get", None),
            (self.edit_url, "patch", {"bio": "Bio baru"}),
            (
                self.complete_url,
                "patch",
                {"nama_panggilan": "Api", "no_hp": "081234567890"},
            ),
        ):
            with self.subTest(url=url):
                if method == "get":
                    response = self.client.get(url)
                else:
                    response = self.client.patch(url, data, format="json")
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_detail_mengembalikan_profil_pengguna_yang_login(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["username"], self.user.username)
        self.assertEqual(response.data["nama"], "Nama dari SSO")
        self.assertFalse(response.data["is_complete"])
        self.assertNotEqual(response.data["username"], self.other_user.username)

    def test_detail_membuat_profil_jika_belum_ada(self):
        user_without_profile = User.objects.create_user(
            username="new-api-user", password="test-pass",
        )
        self.client.force_authenticate(user=user_without_profile)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(Profile.objects.filter(user=user_without_profile).exists())
        self.assertEqual(response.data["username"], user_without_profile.username)

    def test_pengguna_belum_lengkap_dapat_melengkapi_profil(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.complete_url,
            {
                "nama_panggilan": "Api",
                "no_hp": "081234567890",
                "titik_favorit": "Perpustakaan UI",
                "nama": "Nama kiriman klien",
                "faculty": "Fakultas kiriman klien",
                "angkatan": "2099",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.is_complete)
        self.assertEqual(self.profile.nama_panggilan, "Api")
        self.assertEqual(self.profile.nama, "Nama dari SSO")
        self.assertEqual(self.profile.faculty, "Fakultas SSO")
        self.assertEqual(self.profile.angkatan, "2023")

    def test_pelengkapan_profil_menolak_field_wajib_yang_kosong(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.complete_url,
            {"nama_panggilan": "Api", "no_hp": ""},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("no_hp", response.data)

    def test_pengguna_dengan_profil_lengkap_tidak_dapat_melengkapi_lagi(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.patch(
            self.complete_url,
            {"nama_panggilan": "Lain", "no_hp": "081234567890"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"], "Profil sudah lengkap.")

    def test_pengguna_belum_lengkap_tidak_dapat_mengedit_profil(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.edit_url,
            {"bio": "Bio baru"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"], "Lengkapi profil terlebih dahulu.")

    def test_pengguna_dapat_mengedit_field_profil_yang_diizinkan(self):
        self.profile.is_complete = True
        self.profile.nama_panggilan = "Lama"
        self.profile.no_hp = "081234567890"
        self.profile.save()
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.edit_url,
            {
                "nama_panggilan": "Baru",
                "bio": "Bio baru",
                "nama": "Nama kiriman klien",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.nama_panggilan, "Baru")
        self.assertEqual(self.profile.bio, "Bio baru")
        self.assertEqual(self.profile.nama, "Nama dari SSO")

    def test_edit_profil_memvalidasi_nomor_hp(self):
        self.profile.is_complete = True
        self.profile.save()
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            self.edit_url,
            {"no_hp": "nomor-tidak-valid"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("no_hp", response.data)

class MobileTokenExchangeTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="mobile-user", password=None)
        self.user.set_unusable_password()
        self.user.save()
        self.url = reverse("auth_api:token-exchange")
        self.logout_url = reverse("auth_api:token-logout")

    def _create_code(self):
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest(),
        ).rstrip(b"=").decode("ascii")
        raw_code = secrets.token_urlsafe(32)
        auth_code = MobileAuthCode.objects.create(
            user=self.user,
            code_hash=hashlib.sha256(raw_code.encode("utf-8")).hexdigest(),
            code_challenge=challenge,
            expires_at=timezone.now() + timedelta(minutes=2),
        )
        return raw_code, verifier, auth_code

    def test_code_dan_pkce_verifier_menghasilkan_token(self):
        raw_code, verifier, auth_code = self._create_code()
        response = self.client.post(
            self.url,
            {"code": raw_code, "code_verifier": verifier},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        token = Token.objects.get(user=self.user)
        self.assertEqual(response.data, {"token": token.key})
        auth_code.refresh_from_db()
        self.assertIsNotNone(auth_code.consumed_at)

    def test_verifier_salah_ditolak_dan_code_tetap_dapat_dicoba_ulang(self):
        raw_code, verifier, auth_code = self._create_code()
        response = self.client.post(
            self.url,
            {"code": raw_code, "code_verifier": secrets.token_urlsafe(48)},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        auth_code.refresh_from_db()
        self.assertIsNone(auth_code.consumed_at)
        valid_response = self.client.post(
            self.url,
            {"code": raw_code, "code_verifier": verifier},
            format="json",
        )
        self.assertEqual(valid_response.status_code, status.HTTP_200_OK)

    def test_code_kedaluwarsa_atau_sudah_dipakai_ditolak(self):
        raw_code, verifier, auth_code = self._create_code()
        auth_code.expires_at = timezone.now() - timedelta(seconds=1)
        auth_code.save(update_fields=["expires_at"])

        expired = self.client.post(
            self.url,
            {"code": raw_code, "code_verifier": verifier},
            format="json",
        )
        self.assertEqual(expired.status_code, status.HTTP_400_BAD_REQUEST)

        auth_code.expires_at = timezone.now() + timedelta(minutes=2)
        auth_code.consumed_at = timezone.now()
        auth_code.save(update_fields=["expires_at", "consumed_at"])
        reused = self.client.post(
            self.url,
            {"code": raw_code, "code_verifier": verifier},
            format="json",
        )
        self.assertEqual(reused.status_code, status.HTTP_400_BAD_REQUEST)

    def test_token_dapat_mengakses_profile_dan_logout_mencabutnya(self):
        token = Token.objects.create(user=self.user)
        profile_url = reverse("auth_api:profile-detail")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        profile_response = self.client.get(profile_url)
        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)
        logout_response = self.client.post(self.logout_url)
        self.assertEqual(logout_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Token.objects.filter(pk=token.pk).exists())

