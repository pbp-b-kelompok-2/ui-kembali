from rest_framework.authentication import SessionAuthentication
import base64
import hashlib
import hmac
import re

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token

from .models import MobileAuthCode, Profile
from .permissions import IsProfileComplete, IsProfileIncomplete
from .serializers import ProfileCompletionSerializer, ProfileEditSerializer, ProfileSerializer


@api_view(["GET", "HEAD", "POST"])
@authentication_classes([SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated])
def profile_detail(request):
    """Return the authenticated user's profile, creating an empty one if needed."""
    profile, _ = Profile.objects.get_or_create(user=request.user)
    return Response(ProfileSerializer(profile, context={"request": request}).data)


@api_view(["PATCH", "POST"])
@authentication_classes([SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated, IsProfileComplete])
def profile_edit(request):
    """Update only the fields available in the normal profile edit form."""
    profile, _ = Profile.objects.get_or_create(user=request.user)
    serializer = ProfileEditSerializer(
        profile,
        data=request.data,
        partial=True,
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(ProfileSerializer(profile, context={"request": request}).data)


@api_view(["PATCH", "POST"])
@authentication_classes([SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated, IsProfileIncomplete])
def profile_complete(request):
    """Complete an SSO user's profile without accepting SSO-owned fields."""
    profile, _ = Profile.objects.get_or_create(user=request.user)
    serializer = ProfileCompletionSerializer(
        profile,
        data=request.data,
        partial=True,
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save(is_complete=True, peran=profile.peran or "Mahasiswa")
    return Response(ProfileSerializer(profile, context={"request": request}).data)

_CODE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")

@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def token_exchange(request):
    """Exchange a one-use mobile auth code and PKCE verifier for a DRF token."""
    if not isinstance(request.data, dict):
        return Response(
            {"detail": "Payload harus berupa object JSON."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    code = request.data.get("code")
    verifier = request.data.get("code_verifier")
    if not isinstance(code, str) or not code or not isinstance(verifier, str):
        return Response(
            {"detail": "Kode dan code_verifier wajib diisi."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not _CODE_VERIFIER_RE.fullmatch(verifier):
        return Response(
            {"detail": "Kode otorisasi tidak valid atau kedaluwarsa."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest(),
    ).rstrip(b"=").decode("ascii")
    now = timezone.now()
    with transaction.atomic():
        auth_code = (
            MobileAuthCode.objects.select_for_update()
            .select_related("user")
            .filter(code_hash=code_hash, consumed_at__isnull=True, expires_at__gt=now)
            .first()
        )
        if auth_code is None or not hmac.compare_digest(auth_code.code_challenge, challenge):
            return Response(
                {"detail": "Kode otorisasi tidak valid atau kedaluwarsa."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        consumed = MobileAuthCode.objects.filter(
            pk=auth_code.pk,
            consumed_at__isnull=True,
            expires_at__gt=now,
        ).update(consumed_at=now)
        if consumed != 1:
            return Response(
                {"detail": "Kode otorisasi tidak valid atau kedaluwarsa."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        token, _ = Token.objects.get_or_create(user=auth_code.user)
    return Response({"token": token.key})


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def token_logout(request):
    request.auth.delete()
    return Response(status=204)