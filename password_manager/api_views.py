from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import EncryptedPassword
from .services import PasswordService


class PasswordListAPIView(APIView):
    """Безопасный REST API для списка метаданных паролей и создания зашифрованных записей.

    GET никогда не возвращает расшифрованные пароли.
    POST требует валидную мастер-фразу пользователя и никогда не сохраняет plaintext.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        passwords = EncryptedPassword.objects.filter(owner=request.user).order_by("-created_at")
        data = [
            {
                "id": p.id,
                "service": p.title or p.url or p.get_resource_type_display(),
                "url": p.url,
                "username": p.login,
                "resource_type": p.resource_type,
                "notes": p.notes,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in passwords
        ]
        return Response(data)

    def post(self, request):
        data = request.data
        username = (data.get("username") or data.get("login") or "").strip()
        plaintext = data.get("password") or data.get("encrypted_password") or ""
        passphrase = data.get("passphrase") or ""

        if not username or not plaintext or not passphrase:
            return Response(
                {"error": "Поля username, password и passphrase обязательны."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not PasswordService.verify_passphrase(request.user, passphrase):
            return Response(
                {"error": "Неверная ключевая фраза."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            user_enc = PasswordService.encrypt_with_passphrase(plaintext, request.user, passphrase)
            admin_enc = PasswordService.encrypt_for_admin(plaintext)
        except PermissionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        p = EncryptedPassword.objects.create(
            owner=request.user,
            title=(data.get("service") or data.get("title") or "").strip(),
            login=username,
            encrypted_password=user_enc,
            admin_encrypted_copy=admin_enc,
            notes=data.get("notes") or "",
            url=(data.get("url") or "").strip(),
            resource_type=data.get("resource_type") or "website",
        )

        return Response(
            {
                "id": p.id,
                "service": p.title,
                "url": p.url,
                "username": p.login,
                "notes": p.notes,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            },
            status=status.HTTP_201_CREATED,
        )
