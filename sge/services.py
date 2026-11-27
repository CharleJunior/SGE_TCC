"""Regras de negócio compartilhadas entre as views (notas, calendário, atividades, logs)."""
import logging
from collections import defaultdict

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.timesince import timesince

from . import utils
from .models import (
    Activity, Assessment, Event, Grade, Profile, Submission, SystemLog, TeachingAssignment,
)

User = get_user_model()
logger = logging.getLogger("sge")

ROLE_HOME = {
    Profile.STUDENT: "student_dashboard",
    Profile.TEACHER: "teacher_dashboard",
    Profile.ADMIN: "admin_dashboard",
}

DEFAULT_ASSESSMENTS = [("Prova 1", 3), ("Trabalho 1", 2), ("Prova 2", 3), ("Trabalho 2", 2)]

ALLOWED_UPLOAD_EXTENSIONS = {
    "pdf", "doc", "docx", "odt", "xls", "xlsx", "ppt", "pptx", "txt", "csv",
    "png", "jpg", "jpeg", "zip", "rar",
}

EVENT_STYLE = {
    "exam": {"label": "Prova", "icon": "book_open", "color": "bg-red-100 text-red-700"},
    "assignment": {"label": "Trabalho", "icon": "file_text", "color": "bg-blue-100 text-blue-700"},
    "presentation": {"label": "Apresentação", "icon": "users", "color": "bg-purple-100 text-purple-700"},
    "meeting": {"label": "Reunião", "icon": "calendar", "color": "bg-green-100 text-green-700"},
}

ACTIVITY_STATUS = {
    "pending": {"label": "Pendente", "color": "bg-yellow-100 text-yellow-700", "icon": "clock", "order": 0},
    "overdue": {"label": "Atrasada", "color": "bg-red-100 text-red-700", "icon": "alert_circle", "order": 1},
    "completed": {"label": "Concluída", "color": "bg-green-100 text-green-700", "icon": "check_circle_2", "order": 2},
}


# ---------------------------------------------------------------------------
# Usuário / papel / logs
# ---------------------------------------------------------------------------
def display_name(user):
    return (user.get_full_name() or "").strip() or user.email or user.username


def ensure_profiles():
    """Cria o Profile de usuários que já existiam antes de instalar o SGE (superusuário vira admin)."""
    missing = list(User.objects.filter(profile__isnull=True))
    if missing:
        Profile.objects.bulk_create(
            [Profile(user=u, role=Profile.ADMIN if u.is_superuser else Profile.STUDENT) for u in missing]
        )


def get_role(user):
    """'student' | 'teacher' | 'admin' | None."""
    if not user.is_authenticated:
        return None
    profile = getattr(user, "profile", None)  # RelatedObjectDoesNotExist herda de AttributeError
    if profile is not None:
        return profile.role
    return Profile.ADMIN if user.is_superuser else None


def log_event(request, action, details="", level=SystemLog.INFO, user=None):
    """Grava uma linha na tela 'Logs do Sistema'. Nunca derruba a requisição."""
    try:
        actor = user or getattr(request, "user", None)
        if actor is not None and not actor.is_authenticated:
            actor = None
        SystemLog.objects.create(
            user=actor,
            user_label=display_name(actor) if actor else "Visitante",
            action=action[:150],
            details=details,
            level=level,
            ip=(request.META.get("REMOTE_ADDR") or "")[:45] if request is not None else "",
        )
    except Exception:  # noqa: BLE001 - log nunca pode quebrar o fluxo principal
        logger.exception("Falha ao gravar SystemLog")


def time_ago(dt):
    if (timezone.now() - dt).total_seconds() < 60:
        return "agora"
    return f"{timesince(dt, depth=1)} atrás"


def validate_upload(uploaded):
    """Retorna uma mensagem de erro (str) ou None se o arquivo estiver ok."""
    ext = uploaded.name.rsplit(".", 1)[-1].lower() if "." in uploaded.name else ""
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return f"Tipo de arquivo não permitido: {uploaded.name}"
    if uploaded.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        return f"O arquivo {uploaded.name} passa de {settings.MAX_UPLOAD_MB} MB."
    return None


# ---------------------------------------------------------------------------
# Alunos / notas
# ---------------------------------------------------------------------------
def active_students(**profile_filters):
    return (
        User.objects.filter(profile__role=Profile.STUDENT, is_active=True, **profile_filters)
        .select_related("profile", "profile__school_class")
        .order_by("first_name", "last_name", "email")
    )


def student_subject_summaries(student):
    """Notas do aluno agrupadas por matéria: [{name, average, trend, grades:[...]}]."""
    grades = (
        Grade.objects.filter(student=student)
        .select_related("assessment", "assessment__subject")
        .order_by("assessment__subject__name", "assessment__position", "assessment_id")
    )
    grouped = {}
    for grade in grades:
        grouped.setdefault(grade.assessment.subject_id, []).append(grade)

    summaries = []
    for rows in grouped.values():
        pairs = [(float(g.value), g.assessment.weight) for g in rows]
        average = utils.round1(utils.weighted_average(pairs))
        if average is None:
            continue
        trend = "down" if len(rows) >= 2 and float(rows[-1].value) < float(rows[-2].value) else "up"
        summaries.append(
            {
                "name": rows[0].assessment.subject.name,
                "average": average,
                "trend": trend,
                "raw_average": utils.weighted_average(pairs),
                "grades": [
                    {
                        "name": g.assessment.name,
                        "grade": float(g.value),
                        "weight": g.assessment.weight,
                        "date": utils.fmt_date_br(g.assessment.date or timezone.localtime(g.updated_at).date()),
                    }
                    for g in rows
                ],
            }
        )
    return summaries


def overall_average_from_summaries(summaries):
    return utils.round1(utils.mean([s["raw_average"] for s in summaries]))


def overall_averages(student_ids):
    """{id_do_aluno: média geral} (média das médias por matéria) em poucas queries."""
    rows = Grade.objects.filter(student_id__in=list(student_ids)).values_list(
        "student_id", "assessment__subject_id", "value", "assessment__weight"
    )
    per_student = defaultdict(lambda: defaultdict(list))
    for student_id, subject_id, value, weight in rows:
        per_student[student_id][subject_id].append((float(value), weight))
    result = {}
    for student_id, subjects in per_student.items():
        result[student_id] = utils.round1(utils.mean([utils.weighted_average(p) for p in subjects.values()]))
    return result


def monthly_performance(student):
    """[{name:'Mar', grade:7.8}, ...] — média ponderada por mês (últimos 6 meses com nota)."""
    rows = Grade.objects.filter(student=student).select_related("assessment")
    buckets = defaultdict(list)
    for grade in rows:
        day = grade.assessment.date or timezone.localtime(grade.updated_at).date()
        buckets[(day.year, day.month)].append((float(grade.value), grade.assessment.weight))
    data = []
    for (year, month) in sorted(buckets)[-6:]:
        avg = utils.round1(utils.weighted_average(buckets[(year, month)]))
        if avg is not None:
            data.append({"name": utils.MESES_ABREV[month - 1], "grade": avg})
    return data


# ---------------------------------------------------------------------------
# Calendário e atividades do aluno
# ---------------------------------------------------------------------------
def student_events(student, start=None, end=None):
    """Eventos da turma + prazos de atividades ainda não entregues."""
    school_class = student.profile.school_class
    query = Q(school_class__isnull=True)
    if school_class:
        query |= Q(school_class=school_class)
    events = Event.objects.filter(query)
    if start:
        events = events.filter(date__gte=start)
    if end:
        events = events.filter(date__lte=end)
    items = [
        {"title": e.title, "description": e.description, "date": e.date, "type": e.event_type}
        for e in events
    ]
    if school_class:
        pending = (
            Activity.objects.filter(school_class=school_class)
            .exclude(submissions__student=student)
            .select_related("subject")
        )
        if start:
            pending = pending.filter(due_date__gte=start)
        if end:
            pending = pending.filter(due_date__lte=end)
        items += [
            {"title": f"Entrega: {a.title}", "description": a.subject.name, "date": a.due_date, "type": "assignment"}
            for a in pending
        ]
    items.sort(key=lambda i: (i["date"], i["title"]))
    return items


def decorate_event(item):
    style = EVENT_STYLE.get(item["type"], EVENT_STYLE["meeting"])
    return {**item, "label": style["label"], "icon": style["icon"], "color": style["color"],
            "date_label": utils.fmt_date_br(item["date"])}


def student_activity_rows(student):
    school_class = student.profile.school_class
    if not school_class:
        return []
    today = timezone.localdate()
    activities = (
        Activity.objects.filter(school_class=school_class)
        .select_related("subject")
        .prefetch_related("attachments")
    )
    submissions = {s.activity_id: s for s in Submission.objects.filter(student=student, activity__school_class=school_class)}
    rows = []
    for a in activities:
        sub = submissions.get(a.id)
        status = "completed" if sub else ("overdue" if a.due_date < today else "pending")
        style = ACTIVITY_STATUS[status]
        rows.append(
            {
                "id": a.id,
                "title": a.title,
                "subject": a.subject.name,
                "description": a.description,
                "due_date": a.due_date,
                "due_date_label": utils.fmt_date_br(a.due_date),
                "points": a.points,
                "status": status,
                "status_label": style["label"],
                "status_color": style["color"],
                "status_icon": style["icon"],
                "grade": float(sub.grade) if sub and sub.grade is not None else None,
                "attachments": [
                    {"name": att.original_name, "url": reverse("download_attachment", args=[att.id])}
                    for att in a.attachments.all()
                ],
                "submission": (
                    {"name": sub.original_name, "url": reverse("download_submission", args=[sub.id]),
                     "when": timezone.localtime(sub.submitted_at).strftime("%d/%m/%Y %H:%M"),
                     "comment": sub.comment, "graded": sub.grade is not None}
                    if sub else None
                ),
                "_order": style["order"],
            }
        )
    rows.sort(key=lambda r: (r["_order"], r["due_date"], r["id"]))
    return rows


# ---------------------------------------------------------------------------
# Professor
# ---------------------------------------------------------------------------
def assignments_of(teacher):
    return TeachingAssignment.objects.filter(teacher=teacher).select_related("school_class", "subject")


def class_ids_of(teacher):
    return list(assignments_of(teacher).values_list("school_class_id", flat=True).distinct())


def students_of(teacher):
    return active_students(profile__school_class_id__in=class_ids_of(teacher))


def assessments_of(teacher):
    assignments = list(assignments_of(teacher))
    if not assignments:
        return Assessment.objects.none()
    query = Q()
    for a in assignments:
        query |= Q(school_class_id=a.school_class_id, subject_id=a.subject_id)
    return Assessment.objects.filter(query)


def ensure_default_assessments(school_class, subject):
    """Primeira vez que o professor abre a turma/matéria: cria Prova 1, Trabalho 1, Prova 2, Trabalho 2."""
    if Assessment.objects.filter(school_class=school_class, subject=subject).exists():
        return
    for position, (name, weight) in enumerate(DEFAULT_ASSESSMENTS):
        try:
            Assessment.objects.get_or_create(
                school_class=school_class, subject=subject, name=name,
                defaults={"weight": weight, "position": position},
            )
        except IntegrityError:  # duas abas abertas ao mesmo tempo
            pass


def class_subject_matrix(school_class, subject):
    """Tabela de lançamento: avaliações, alunos e notas (strings com ponto, para <input type=number>)."""
    assessments = list(Assessment.objects.filter(school_class=school_class, subject=subject))
    students = list(active_students(profile__school_class=school_class))
    values = {
        (g.student_id, g.assessment_id): g.value
        for g in Grade.objects.filter(assessment__in=assessments, student__in=students)
    }
    rows = []
    for student in students:
        pairs, grades = [], {}
        for assessment in assessments:
            value = values.get((student.id, assessment.id))
            grades[assessment.id] = f"{value:.2f}".rstrip("0").rstrip(".") if value is not None else None
            if value is not None:
                pairs.append((float(value), assessment.weight))
        average = utils.round1(utils.weighted_average(pairs))
        rows.append(
            {
                "id": student.id,
                "name": display_name(student),
                "grades": grades,
                "average": average,
                "average_display": utils.fmt_num(average),
                "status": utils.status_from_average(average),
            }
        )
    return assessments, rows


def class_stats_from_rows(rows):
    averages = [r["average"] for r in rows if r["average"] is not None]
    return {
        "total": len(rows),
        "class_average": utils.fmt_num(utils.mean(averages)),
        "approved": sum(1 for r in rows if r["status"] == "approved"),
        "recovery": sum(1 for r in rows if r["status"] == "recovery"),
    }
