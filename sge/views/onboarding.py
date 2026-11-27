"""Cadastro da escola (primeiro acesso): formulário -> e-mail de confirmação -> cria o administrador."""
import re

from django.contrib import messages
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.utils import timezone

from .. import onboarding
from ..models import SchoolSettings, SystemLog
from ..services import ROLE_HOME, log_event
from .auth import AUTH_BACKEND

YEAR_RE = re.compile(r"^\d{4}(/\d{4})?$")


def _client_ip(request):
    return (request.META.get("REMOTE_ADDR") or "")[:45]


def register_school(request):
    if request.user.is_authenticated:
        return redirect("login")

    state = onboarding.status()
    if state == "closed":
        messages.error(request, "Esta instalação já foi configurada. Entre com o seu e-mail ou peça acesso ao administrador.")
        return redirect("login")
    if state == "disabled":
        return render(request, "register_school.html", {"state": "disabled"})

    form = {"academic_year": str(timezone.localdate().year)}
    errors = []

    if request.method == "POST":
        form = {
            "school_name": " ".join((request.POST.get("school_name") or "").split()),
            "academic_year": (request.POST.get("academic_year") or "").strip(),
            "school_phone": (request.POST.get("school_phone") or "").strip()[:30],
            "admin_name": " ".join((request.POST.get("admin_name") or "").split()),
            "admin_email": (request.POST.get("admin_email") or "").strip().lower(),
        }
        ip = _client_ip(request)

        if not 3 <= len(form["school_name"]) <= 150:
            errors.append("Informe o nome da escola (3 a 150 caracteres).")
        if not YEAR_RE.match(form["academic_year"]):
            errors.append("Informe o ano letivo, por exemplo 2026 ou 2026/2027.")
        if not 3 <= len(form["admin_name"]) <= 150:
            errors.append("Informe o nome completo do administrador.")
        try:
            validate_email(form["admin_email"])
        except ValidationError:
            errors.append("Informe um e-mail válido para o administrador.")
        if onboarding.code_required() and not onboarding.code_is_valid(request.POST.get("setup_code")):
            errors.append("Código de ativação inválido.")
            log_event(request, "Cadastro de escola recusado", "Código de ativação incorreto", SystemLog.WARNING)
        if not errors and onboarding.too_many_requests(ip):
            errors.append("Muitas tentativas. Aguarde um pouco e tente novamente.")

        if not errors:
            raw, registration = onboarding.create_registration(form, ip)
            if onboarding.send_confirmation(request, raw, registration):
                log_event(request, "Cadastro de escola solicitado", f"{form['school_name']} — {form['admin_email']}", SystemLog.INFO)
                request.session["register_email"] = form["admin_email"]
                return redirect("register_sent")
            errors.append("Não foi possível enviar o e-mail de confirmação. Confira as configurações de e-mail do servidor.")
            log_event(request, "Falha no envio de email", f"Cadastro de escola: {form['admin_email']}", SystemLog.ERROR)

    context = {"state": "open", "form": form, "errors": errors, "code_required": onboarding.code_required()}
    return render(request, "register_school.html", context, status=400 if errors else 200)


def register_sent(request):
    return render(request, "register_sent.html", {"email": request.session.get("register_email", "")})


def register_confirm(request, token):
    """GET mostra o botão de confirmação; só o POST cria o administrador (evita scanners de e-mail)."""
    registration = onboarding.find_valid(token) if onboarding.needs_setup() else None

    if request.method == "POST":
        if registration is None:
            messages.error(request, "Link inválido, expirado ou cadastro já concluído.")
            return redirect("login")
        try:
            user = onboarding.complete(registration)
        except onboarding.SetupAlreadyDone:
            messages.error(request, "Esta instalação já foi configurada por outro cadastro.")
            return redirect("login")
        login(request, user, backend=AUTH_BACKEND)
        request.session.set_expiry(max(1, SchoolSettings.load().session_timeout) * 60)
        request.session.pop("register_email", None)
        log_event(request, "Escola cadastrada", f"{registration.school_name} — administrador {user.email}", SystemLog.SUCCESS, user=user)
        messages.success(request, "Escola cadastrada! Agora cadastre as turmas e matérias em /admin/ e adicione seus usuários.")
        return redirect(ROLE_HOME["admin"])

    context = {"valid": registration is not None, "token": token, "registration": registration}
    return render(request, "register_confirm.html", context, status=200 if registration else 410)
