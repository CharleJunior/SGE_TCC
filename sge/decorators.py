from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

from .services import ROLE_HOME, get_role


def role_required(*roles):
    """Só deixa passar usuários logados com um dos papéis informados."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("login")
            role = get_role(request.user)
            if role not in roles:
                messages.error(request, "Você não tem permissão para acessar essa página.")
                return redirect(ROLE_HOME[role]) if role in ROLE_HOME else redirect("login")
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
