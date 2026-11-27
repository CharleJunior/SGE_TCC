"""Painel do Administrador (Dashboard, Usuários, Logs, Configurações)."""
import csv
import json
import shutil
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction
from django.db.models import Avg, Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .. import backup, utils
from ..decorators import role_required
from ..models import (
    Activity, Profile, SchoolClass, SchoolSettings, Submission, SystemLog,
)
from ..services import display_name, ensure_profiles, log_event, overall_averages, time_ago

User = get_user_model()

ROLE_LABELS = {"student": "Aluno", "teacher": "Professor", "admin": "Administrador"}
ROLE_COLORS = {
    "student": "bg-blue-100 text-blue-700",
    "teacher": "bg-green-100 text-green-700",
    "admin": "bg-purple-100 text-purple-700",
}
LEVEL_LABELS = {"info": "Info", "success": "Sucesso", "warning": "Aviso", "error": "Erro"}
LEVEL_COLORS = {
    "info": "bg-blue-100 text-blue-700",
    "success": "bg-green-100 text-green-700",
    "warning": "bg-yellow-100 text-yellow-700",
    "error": "bg-red-100 text-red-700",
}
LEVEL_ICON = {
    "info": ("bg-blue-100", "text-blue-600"),
    "success": ("bg-green-100", "text-green-600"),
    "warning": ("bg-yellow-100", "text-yellow-600"),
    "error": ("bg-red-100", "text-red-600"),
}
LOG_LIMIT = 500
TIMEZONES = {"America/Sao_Paulo", "America/Manaus", "America/Rio_Branco"}
NOTIFICATION_FIELDS = [
    ("email_notifications", "Notificações por Email", "Enviar notificações importantes por email"),
    ("grade_alerts", "Alertas de Notas", "Notificar alunos quando novas notas forem lançadas"),
    ("activity_reminders", "Lembretes de Atividades", "Lembrar alunos sobre prazos de entrega próximos"),
    ("system_alerts", "Alertas do Sistema", "Notificar administradores sobre eventos importantes"),
    ("weekly_reports", "Relatórios Semanais", "Enviar resumo semanal para professores e coordenadores"),
]


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def _system_health():
    metrics = []
    try:
        total, used, _free = shutil.disk_usage(settings.BASE_DIR)
        pct = int(used / total * 100)
        metrics.append({"name": "Armazenamento em disco", "value": pct, "status": "warning" if pct >= 80 else "normal", "is_count": False})
    except OSError:
        pass
    try:
        import psutil

        cpu = int(psutil.cpu_percent(interval=0.2))
        mem = int(psutil.virtual_memory().percent)
        metrics.append({"name": "Uso de CPU", "value": cpu, "status": "warning" if cpu >= 80 else "normal", "is_count": False})
        metrics.append({"name": "Uso de memória", "value": mem, "status": "warning" if mem >= 85 else "normal", "is_count": False})
    except ImportError:
        pass
    started = time.perf_counter()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        metrics.append({"name": "Resposta do banco (ms)", "value": int((time.perf_counter() - started) * 1000), "status": "normal", "is_count": True})
    except Exception:  # noqa: BLE001
        metrics.append({"name": "Banco de dados", "value": "offline", "status": "warning", "is_count": True})
    active = User.objects.filter(last_login__gte=timezone.now() - timedelta(minutes=15)).count()
    metrics.append({"name": "Acessos nos últimos 15 min", "value": active, "status": "normal", "is_count": True})
    return metrics


@role_required("admin")
def admin_dashboard(request):
    ensure_profiles()
    since = timezone.now() - timedelta(days=30)
    totals = dict(Profile.objects.values_list("role").annotate(n=Count("id")))
    recent = dict(Profile.objects.filter(user__date_joined__gte=since).values_list("role").annotate(n=Count("id")))
    count = lambda role: totals.get(role, 0)  # noqa: E731
    new = lambda *roles: sum(recent.get(r, 0) for r in roles)  # noqa: E731

    stats = [
        {"label": "Total de Usuários", "value": sum(totals.values()), "change": f"+{new('student', 'teacher', 'admin')}", "icon": "users", "color": "text-blue-600"},
        {"label": "Professores", "value": count("teacher"), "change": f"+{new('teacher')}", "icon": "graduation_cap", "color": "text-green-600"},
        {"label": "Alunos", "value": count("student"), "change": f"+{new('student')}", "icon": "users", "color": "text-purple-600"},
        {"label": "Administradores", "value": count("admin"), "change": f"+{new('admin')}", "icon": "shield", "color": "text-orange-600"},
    ]

    cfg = SchoolSettings.load()
    alerts = []
    if not SchoolClass.objects.exists():
        alerts.append({"severity": "info", "message": "Primeiros passos: cadastre as turmas, as matérias e os vínculos dos professores em /admin/."})
    no_class = Profile.objects.filter(role="student", user__is_active=True, school_class__isnull=True).count()
    if no_class:
        alerts.append({"severity": "warning", "message": f"{no_class} aluno(s) sem turma definida (cadastre em /admin/)."})
    uncovered = SchoolClass.objects.filter(assignments__isnull=True).count()
    if uncovered:
        alerts.append({"severity": "warning", "message": f"{uncovered} turma(s) sem nenhum professor vinculado."})
    inactive = User.objects.filter(is_active=False).count()
    if inactive:
        alerts.append({"severity": "info", "message": f"{inactive} usuário(s) inativo(s)."})
    waiting = Submission.objects.filter(grade__isnull=True).count()
    if waiting:
        alerts.append({"severity": "info", "message": f"{waiting} entrega(s) aguardando correção dos professores."})
    if cfg.last_backup_at is None:
        alerts.append({"severity": "info", "message": "Nenhum backup foi executado ainda (Configurações > Backup)."})
    elif timezone.now() - cfg.last_backup_at > timedelta(days=7):
        alerts.append({"severity": "warning", "message": "O último backup tem mais de 7 dias."})

    logs = SystemLog.objects.all()[:6]
    recent_activities = [
        {
            "user": log.user_label or "Sistema", "action": log.action, "details": log.details,
            "time": time_ago(log.created_at),
            "bg_color": LEVEL_ICON[log.level][0], "text_color": LEVEL_ICON[log.level][1],
        }
        for log in logs
    ]

    student_ids = list(Profile.objects.filter(role="student").values_list("user_id", flat=True))
    general_average = utils.mean(list(overall_averages(student_ids).values()))
    attendance = Profile.objects.filter(role="student").aggregate(a=Avg("attendance"))["a"]
    quick_stats = [
        {"icon": "trending_up", "value": Activity.objects.count(), "label": "Atividades Criadas", "bg_color": "bg-blue-100", "text_color": "text-blue-600"},
        {"icon": "activity", "value": Submission.objects.count(), "label": "Entregas Realizadas", "bg_color": "bg-green-100", "text_color": "text-green-600"},
        {"icon": "users", "value": f"{round(float(attendance))}%" if attendance is not None else "-", "label": "Presença Média", "bg_color": "bg-purple-100", "text_color": "text-purple-600"},
        {"icon": "graduation_cap", "value": utils.fmt_num(general_average), "label": "Média Geral", "bg_color": "bg-orange-100", "text_color": "text-orange-600"},
    ]

    context = {
        "stats": stats,
        "alerts": alerts,
        "user_distribution_json": json.dumps([
            {"name": "Alunos", "value": count("student"), "color": "#8b5cf6"},
            {"name": "Professores", "value": count("teacher"), "color": "#10b981"},
            {"name": "Admins", "value": count("admin"), "color": "#f59e0b"},
        ]),
        "system_health": _system_health(),
        "recent_activities": recent_activities,
        "quick_stats": quick_stats,
    }
    return render(request, "admin_panel/dashboard.html", context)


# ---------------------------------------------------------------------------
# Usuários
# ---------------------------------------------------------------------------
@role_required("admin")
def admin_users(request):
    ensure_profiles()
    search = (request.GET.get("q") or "").strip()
    role_filter = request.GET.get("role", "all")

    queryset = User.objects.select_related("profile").order_by("-date_joined")
    if search:
        queryset = queryset.filter(
            Q(first_name__icontains=search) | Q(last_name__icontains=search) | Q(email__icontains=search)
        )
    if role_filter in ROLE_LABELS:
        queryset = queryset.filter(profile__role=role_filter)

    users = []
    for u in queryset:
        role = u.profile.role
        name = display_name(u)
        users.append(
            {
                "id": u.id, "name": name, "initials": utils.initials(name), "email": u.email,
                "role": role, "role_label": ROLE_LABELS[role], "role_color": ROLE_COLORS[role],
                "status": "active" if u.is_active else "inactive",
                "created_at": utils.fmt_date_br(timezone.localtime(u.date_joined).date()),
            }
        )

    totals = dict(Profile.objects.values_list("role").annotate(n=Count("id")))
    context = {
        "users": users,
        "search_term": search,
        "role_filter": role_filter,
        "classes": SchoolClass.objects.all(),
        "user_stats": {
            "total": sum(totals.values()),
            "students": totals.get("student", 0),
            "teachers": totals.get("teacher", 0),
            "admins": totals.get("admin", 0),
            "active": User.objects.filter(is_active=True).count(),
        },
    }
    return render(request, "admin_panel/users.html", context)


@role_required("admin")
@require_POST
def admin_create_user(request):
    name = " ".join((request.POST.get("name") or "").split())
    email = (request.POST.get("email") or "").strip().lower()
    role = request.POST.get("role")
    class_id = (request.POST.get("school_class") or "").strip()

    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, "Informe um email válido.")
        return redirect("admin_users")
    if not name or role not in ROLE_LABELS:
        messages.error(request, "Preencha o nome e escolha o tipo de usuário.")
        return redirect("admin_users")
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        messages.error(request, "Já existe um usuário com esse email.")
        return redirect("admin_users")

    school_class = None
    if role == "student" and class_id.isdigit():
        school_class = SchoolClass.objects.filter(pk=int(class_id)).first()

    first, _, last = name.partition(" ")
    with transaction.atomic():
        user = User(username=email[:150], email=email, first_name=first[:150], last_name=last[:150])
        user.set_unusable_password()  # o acesso é só por Magic Link
        if role == "admin":
            user.is_staff = user.is_superuser = True  # também acessa /admin/ (turmas, vínculos)
        user.save()  # o signal cria o Profile
        Profile.objects.filter(user=user).update(role=role, school_class=school_class)

    log_event(request, "Usuário criado", f"{name} ({ROLE_LABELS[role]}) — {email}", SystemLog.SUCCESS)
    messages.success(request, "Usuário adicionado! Ele já pode pedir o link de acesso na tela de login.")
    return redirect("admin_users")


def _other_active_admin_exists(excluding_user):
    return Profile.objects.filter(role="admin", user__is_active=True).exclude(user=excluding_user).exists()


@role_required("admin")
@require_POST
def admin_toggle_user_status(request, user_id):
    target = get_object_or_404(User.objects.select_related("profile"), pk=user_id)
    if target == request.user:
        messages.error(request, "Você não pode desativar a própria conta.")
    elif target.is_active and target.profile.role == "admin" and not _other_active_admin_exists(target):
        messages.error(request, "Este é o último administrador ativo.")
    else:
        target.is_active = not target.is_active
        target.save(update_fields=["is_active"])
        state = "ativado" if target.is_active else "desativado"
        log_event(request, "Status de usuário alterado", f"{display_name(target)} foi {state}", SystemLog.WARNING)
        messages.success(request, f"Usuário {state}.")
    return redirect("admin_users")


@role_required("admin")
@require_POST
def admin_delete_user(request, user_id):
    target = get_object_or_404(User.objects.select_related("profile"), pk=user_id)
    if target == request.user:
        messages.error(request, "Você não pode excluir a própria conta.")
    elif target.profile.role == "admin" and not _other_active_admin_exists(target):
        messages.error(request, "Este é o último administrador ativo.")
    else:
        label = f"{display_name(target)} ({target.email})"
        target.delete()
        log_event(request, "Usuário removido", label, SystemLog.WARNING)
        messages.success(request, "Usuário removido com sucesso!")
    return redirect("admin_users")


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------
def _filtered_logs(request):
    search = (request.GET.get("q") or "").strip()
    level = request.GET.get("type", "all")
    queryset = SystemLog.objects.all()
    if search:
        queryset = queryset.filter(
            Q(user_label__icontains=search) | Q(action__icontains=search) | Q(details__icontains=search) | Q(ip__icontains=search)
        )
    if level in LEVEL_LABELS:
        queryset = queryset.filter(level=level)
    return queryset, search, level


@role_required("admin")
def admin_logs(request):
    queryset, search, level = _filtered_logs(request)
    logs = [
        {
            "timestamp": timezone.localtime(log.created_at).strftime("%Y-%m-%d %H:%M:%S"),
            "user": log.user_label or "Sistema", "action": log.action, "details": log.details, "ip": log.ip or "-",
            "type_label": LEVEL_LABELS[log.level], "type_color": LEVEL_COLORS[log.level],
        }
        for log in queryset[:LOG_LIMIT]
    ]
    totals = dict(SystemLog.objects.values_list("level").annotate(n=Count("id")))
    context = {
        "logs": logs,
        "logs_truncated": queryset.count() > LOG_LIMIT,
        "logs_limit": LOG_LIMIT,
        "search_term": search,
        "type_filter": level,
        "log_stats": {
            "total": sum(totals.values()),
            "info": totals.get("info", 0), "success": totals.get("success", 0),
            "warning": totals.get("warning", 0), "error": totals.get("error", 0),
        },
    }
    return render(request, "admin_panel/logs.html", context)


@role_required("admin")
def admin_export_logs(request):
    queryset, _, _ = _filtered_logs(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="logs-sge.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Data/Hora", "Usuário", "Ação", "Detalhes", "Tipo", "IP"])
    for log in queryset.iterator():
        writer.writerow([
            timezone.localtime(log.created_at).strftime("%d/%m/%Y %H:%M:%S"),
            log.user_label, log.action, log.details, LEVEL_LABELS[log.level], log.ip,
        ])
    log_event(request, "Logs exportados", "Exportação CSV dos logs do sistema", SystemLog.INFO)
    return response


# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
@role_required("admin")
def admin_settings(request):
    cfg = SchoolSettings.load()
    context = {
        "system_settings": cfg,
        "notification_fields": [
            {"name": name, "label": label, "description": desc, "checked": getattr(cfg, name)}
            for name, label, desc in NOTIFICATION_FIELDS
        ],
        "security": {
            "two_factor_auth": cfg.two_factor_auth, "session_timeout": cfg.session_timeout,
            "link_expiry": cfg.link_expiry, "max_login_attempts": cfg.max_login_attempts,
        },
        "backup": {
            "auto_backup": cfg.auto_backup, "frequency": cfg.backup_frequency,
            "time": cfg.backup_time.strftime("%H:%M"), "retention_days": cfg.retention_days,
        },
        "last_backup": {
            "datetime": timezone.localtime(cfg.last_backup_at).strftime("%d/%m/%Y %H:%M") if cfg.last_backup_at else "Nunca",
            "size": cfg.last_backup_size or "-",
            "status": cfg.last_backup_status or "-",
        },
    }
    return render(request, "admin_panel/settings.html", context)


def _int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _parse_time(value):
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime((value or "").strip(), fmt).time()
        except ValueError:
            continue
    return None


@role_required("admin")
@require_POST
def admin_save_settings(request):
    cfg = SchoolSettings.load()
    post = request.POST
    section = post.get("form_section")

    if section == "system":
        cfg.school_name = (post.get("school_name") or cfg.school_name).strip()[:150]
        cfg.academic_year = (post.get("academic_year") or cfg.academic_year).strip()[:9]
        cfg.school_phone = (post.get("school_phone") or "").strip()[:30]
        email = (post.get("school_email") or "").strip()
        try:
            validate_email(email)
            cfg.school_email = email
        except ValidationError:
            messages.error(request, "Email institucional inválido (os demais campos foram salvos).")
        if post.get("timezone") in TIMEZONES:
            cfg.timezone = post.get("timezone")
    elif section == "notifications":
        for name, _label, _desc in NOTIFICATION_FIELDS:
            setattr(cfg, name, post.get(name) == "on")  # checkbox desmarcado não vem no POST
    elif section == "security":
        cfg.two_factor_auth = post.get("two_factor_auth") == "on"
        cfg.session_timeout = _int(post.get("session_timeout"), cfg.session_timeout, 5, 1440)
        cfg.link_expiry = _int(post.get("link_expiry"), cfg.link_expiry, 1, 1440)
        cfg.max_login_attempts = _int(post.get("max_login_attempts"), cfg.max_login_attempts, 1, 50)
    elif section == "backup":
        cfg.auto_backup = post.get("auto_backup") == "on"
        if post.get("backup_frequency") in dict(SchoolSettings.FREQUENCIES):
            cfg.backup_frequency = post.get("backup_frequency")
        parsed = _parse_time(post.get("backup_time"))
        if parsed:
            cfg.backup_time = parsed
        cfg.retention_days = _int(post.get("retention_days"), cfg.retention_days, 1, 3650)
    else:
        messages.error(request, "Seção de configuração inválida.")
        return redirect("admin_settings")

    cfg.save()
    log_event(request, "Configurações alteradas", f"Seção: {section}", SystemLog.INFO)
    messages.success(request, "Configurações salvas!")
    return redirect(f"{reverse('admin_settings')}#{section}")


@role_required("admin")
@require_POST
def admin_run_backup(request):
    ok, message = backup.run_backup()
    if ok:
        log_event(request, "Backup executado", message, SystemLog.SUCCESS)
        messages.success(request, message)
    else:
        cfg = SchoolSettings.load()
        cfg.last_backup_status = "Falhou"
        cfg.save(update_fields=["last_backup_status"])
        log_event(request, "Falha no backup", message, SystemLog.ERROR)
        messages.error(request, message)
    return redirect(f"{reverse('admin_settings')}#backup")
