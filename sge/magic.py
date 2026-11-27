"""Login por Magic Link: gera o token, envia o e-mail e valida o clique."""
import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import LoginToken, SchoolSettings
from .services import display_name

logger = logging.getLogger("sge")

RATE_WINDOW_MINUTES = 15


def _hash(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def too_many_requests(user):
    """Limite de pedidos de link (configurável em Configurações > Segurança)."""
    limit = max(1, SchoolSettings.load().max_login_attempts)
    since = timezone.now() - timedelta(minutes=RATE_WINDOW_MINUTES)
    return LoginToken.objects.filter(user=user, created_at__gte=since).count() >= limit


def create_token(user, ip=""):
    minutes = max(1, SchoolSettings.load().link_expiry)
    raw = secrets.token_urlsafe(32)
    LoginToken.objects.filter(expires_at__lt=timezone.now() - timedelta(days=1)).delete()  # limpeza
    LoginToken.objects.create(
        user=user, token_hash=_hash(raw), expires_at=timezone.now() + timedelta(minutes=minutes),
        requested_ip=(ip or "")[:45],
    )
    return raw, minutes


def build_link(request, raw_token):
    path = reverse("magic_login", args=[raw_token])
    return f"{settings.SITE_URL}{path}" if settings.SITE_URL else request.build_absolute_uri(path)


def send_magic_link(request, user):
    """Cria o token e envia o e-mail. Retorna True/False (nunca levanta exceção)."""
    raw, minutes = create_token(user, request.META.get("REMOTE_ADDR", ""))
    context = {
        "name": display_name(user),
        "link": build_link(request, raw),
        "minutes": minutes,
        "school_name": SchoolSettings.load().school_name,
    }
    subject = f"Seu link de acesso — {context['school_name']}"
    text = render_to_string("emails/magic_link.txt", context)
    html = render_to_string("emails/magic_link.html", context)
    try:
        message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [user.email])
        message.attach_alternative(html, "text/html")
        message.send(fail_silently=False)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Falha ao enviar o e-mail do Magic Link para %s", user.email)
        return False


def find_valid_token(raw_token):
    token = (
        LoginToken.objects.select_related("user")
        .filter(token_hash=_hash(raw_token), used_at__isnull=True, expires_at__gt=timezone.now())
        .first()
    )
    if token and token.user.is_active:
        return token
    return None


def consume(token):
    """Marca como usado. Retorna False se outra requisição já usou (uso único garantido)."""
    updated = LoginToken.objects.filter(pk=token.pk, used_at__isnull=True).update(used_at=timezone.now())
    return updated == 1
