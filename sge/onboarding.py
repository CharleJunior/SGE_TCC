"""Cadastro (onboarding) da escola: cria o primeiro administrador sem precisar do dono do código.

Regras de segurança:
  * O cadastro só existe enquanto NÃO há nenhum administrador no sistema (depois fecha sozinho).
  * Exige o CÓDIGO DE ATIVAÇÃO (SETUP_CODE no .env). Em produção, sem o código definido, fica desativado.
  * O administrador só é criado depois de confirmar o e-mail (link de uso único, guardado como hash).
  * No máximo 5 pedidos por hora por IP.

Hoje o sistema atende UMA escola por instalação. Para virar SaaS (várias escolas), este módulo é o ponto
de troca: o código de ativação vira plano/pagamento e a confirmação passa a criar um novo "tenant".
"""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import Profile, SchoolRegistration, SchoolSettings

User = get_user_model()
logger = logging.getLogger("sge")

EXPIRY_HOURS = 24
MAX_REQUESTS_PER_HOUR = 5


class SetupAlreadyDone(Exception):
    """Já existe um administrador (ou o pedido já foi usado)."""


def _hash(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def needs_setup():
    return not Profile.objects.filter(role=Profile.ADMIN).exists()


def status():
    """'open' (pode cadastrar) | 'closed' (já configurado) | 'disabled' (produção sem SETUP_CODE)."""
    if not needs_setup():
        return "closed"
    if not settings.SETUP_CODE and not settings.DEBUG:
        return "disabled"
    return "open"


def code_required():
    return bool(settings.SETUP_CODE)


def code_is_valid(value):
    expected = settings.SETUP_CODE
    if not expected:
        return True
    return hmac.compare_digest((value or "").strip().encode("utf-8"), expected.encode("utf-8"))


def too_many_requests(ip):
    since = timezone.now() - timedelta(hours=1)
    return SchoolRegistration.objects.filter(requested_ip=ip[:45], created_at__gte=since).count() >= MAX_REQUESTS_PER_HOUR


def create_registration(data, ip):
    raw = secrets.token_urlsafe(32)
    SchoolRegistration.objects.filter(expires_at__lt=timezone.now() - timedelta(days=7)).delete()  # limpeza
    registration = SchoolRegistration.objects.create(
        token_hash=_hash(raw), expires_at=timezone.now() + timedelta(hours=EXPIRY_HOURS),
        requested_ip=ip[:45], **data,
    )
    return raw, registration


def send_confirmation(request, raw, registration):
    """Envia o e-mail de confirmação. Retorna True/False (nunca levanta exceção)."""
    path = reverse("register_confirm", args=[raw])
    link = f"{settings.SITE_URL}{path}" if settings.SITE_URL else request.build_absolute_uri(path)
    context = {"name": registration.admin_name, "school_name": registration.school_name, "link": link, "hours": EXPIRY_HOURS}
    try:
        message = EmailMultiAlternatives(
            f"Confirme o cadastro da escola {registration.school_name}",
            render_to_string("emails/register_confirm.txt", context),
            settings.DEFAULT_FROM_EMAIL, [registration.admin_email],
        )
        message.attach_alternative(render_to_string("emails/register_confirm.html", context), "text/html")
        message.send(fail_silently=False)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Falha ao enviar o e-mail de cadastro para %s", registration.admin_email)
        return False


def find_valid(raw):
    return SchoolRegistration.objects.filter(
        token_hash=_hash(raw), used_at__isnull=True, expires_at__gt=timezone.now()
    ).first()


def complete(registration):
    """Cria o administrador e grava os dados da escola. Levanta SetupAlreadyDone se já houver admin.

    O `select_for_update` serializa duas confirmações simultâneas: só a primeira vence.
    """
    SchoolSettings.load()
    with transaction.atomic():
        cfg = SchoolSettings.objects.select_for_update().get(pk=1)
        if not needs_setup():
            raise SetupAlreadyDone
        used = SchoolRegistration.objects.filter(pk=registration.pk, used_at__isnull=True).update(used_at=timezone.now())
        if used != 1:
            raise SetupAlreadyDone

        email = registration.admin_email.strip().lower()
        first, _, last = registration.admin_name.strip().partition(" ")
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User(username=email[:150], email=email)
            user.set_unusable_password()
        user.first_name, user.last_name = first[:150], last[:150]
        user.is_active = True
        user.is_staff = user.is_superuser = True  # também acessa /admin/ (turmas, matérias, vínculos)
        user.save()
        Profile.objects.update_or_create(user=user, defaults={"role": Profile.ADMIN, "school_class": None})

        cfg.school_name = registration.school_name
        cfg.academic_year = registration.academic_year
        cfg.school_phone = registration.school_phone
        cfg.school_email = email
        cfg.save()

        SchoolRegistration.objects.filter(used_at__isnull=True).update(used_at=timezone.now())  # invalida os demais
    return user
