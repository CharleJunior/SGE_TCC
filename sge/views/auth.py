"""Login por Magic Link, confirmação do clique e logout."""
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .. import magic, onboarding
from ..models import SchoolSettings, SystemLog
from ..services import ROLE_HOME, display_name, ensure_profiles, get_role, log_event

User = get_user_model()
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"

GENERIC_OK = (
    "Se o email estiver cadastrado, você receberá o link de acesso em instantes. "
    "Confira também a caixa de spam."
)


def login_view(request):
    if request.user.is_authenticated:
        role = get_role(request.user)
        if role in ROLE_HOME:
            return redirect(ROLE_HOME[role])
        logout(request)

    if request.method == "POST":
        email = (request.POST.get("email") or "").strip().lower()
        role = request.POST.get("role")
        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, "Informe um email válido.")
            return redirect("login")
        if role not in ROLE_HOME:
            messages.error(request, "Tipo de acesso inválido.")
            return redirect("login")

        ensure_profiles()
        user = User.objects.filter(email__iexact=email, is_active=True, profile__role=role).first()
        if user is None:
            # Mesma resposta para email existente ou não (evita descobrir quem é cadastrado)
            log_event(request, "Tentativa de acesso", f"Email não cadastrado ou perfil incorreto: {email}", SystemLog.WARNING)
        elif magic.too_many_requests(user):
            log_event(request, "Limite de links excedido", f"Muitos pedidos de link para {email}", SystemLog.WARNING, user=user)
        elif magic.send_magic_link(request, user):
            log_event(request, "Link de acesso enviado", f"Magic Link enviado para {email}", SystemLog.INFO, user=user)
        else:
            log_event(request, "Falha no envio de email", f"Não foi possível enviar o link para {email}", SystemLog.ERROR, user=user)
        messages.success(request, GENERIC_OK)
        return redirect("login")

    return render(request, "login.html", {"show_register": onboarding.status() == "open"})


def magic_login(request, token):
    """GET mostra o botão 'Entrar'; só o POST consome o link.

    Isso evita que o link seja 'gasto' por scanners de e-mail que abrem links automaticamente.
    """
    valid = magic.find_valid_token(token)

    if request.method == "POST":
        if valid is None or not magic.consume(valid):
            messages.error(request, "Link inválido ou expirado. Solicite um novo.")
            return redirect("login")
        user = valid.user
        login(request, user, backend=AUTH_BACKEND)
        request.session.set_expiry(max(1, SchoolSettings.load().session_timeout) * 60)
        log_event(request, "Login realizado", f"{display_name(user)} entrou no sistema", SystemLog.SUCCESS, user=user)
        role = get_role(user)
        return redirect(ROLE_HOME.get(role, "login"))

    context = {"valid": valid is not None, "token": token, "user_name": display_name(valid.user) if valid else ""}
    return render(request, "magic_link.html", context, status=200 if valid else 410)


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        log_event(request, "Logout", f"{display_name(request.user)} saiu do sistema", SystemLog.INFO)
    logout(request)
    return redirect("login")
