"""Área do Aluno."""
import calendar
import json
from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .. import utils
from ..decorators import role_required
from ..models import NOTE_COLORS, Activity, Grade, Submission, StudentNote, SystemLog
from ..services import (
    decorate_event, log_event, monthly_performance, overall_average_from_summaries,
    student_activity_rows, student_events, student_subject_summaries, validate_upload,
)


@role_required("student")
def student_dashboard(request):
    user = request.user
    today = timezone.localdate()

    summaries = student_subject_summaries(user)
    overall = overall_average_from_summaries(summaries)

    pending = [a for a in student_activity_rows(user) if a["status"] == "pending"]
    due_this_week = sum(1 for a in pending if a["due_date"] <= today + timedelta(days=7))

    events = [e for e in student_events(user, start=today) if e["type"] != "meeting"]
    exams_soon = sum(1 for e in events if e["type"] == "exam" and e["date"] <= today + timedelta(days=10))

    recent = (
        Grade.objects.filter(student=user)
        .select_related("assessment__subject")
        .order_by("-updated_at", "-id")[:5]
    )

    context = {
        "stats": {
            "average": utils.fmt_num(overall),
            "pending_activities": len(pending),
            "pending_activities_note": f"{due_this_week} para esta semana",
            "upcoming_exams_count": exams_soon,
            "attendance": f"{int(round(float(user.profile.attendance)))}%",
        },
        "recent_grades": [
            {
                "subject": g.assessment.subject.name,
                "grade": float(g.value),
                "max_grade": 10,
                "percent": utils.percent(g.value),
            }
            for g in recent
        ],
        "upcoming_exams": [
            {"subject": e["title"], "type": decorate_event(e)["label"], "date": utils.fmt_date_br(e["date"])}
            for e in events[:3]
        ],
        "performance_data_json": json.dumps(monthly_performance(user)),
    }
    return render(request, "student/dashboard.html", context)


@role_required("student")
def student_grades(request):
    summaries = student_subject_summaries(request.user)
    overall = overall_average_from_summaries(summaries)
    context = {
        "subjects": summaries,
        "overall_average": overall,
        "overall_average_percent": utils.percent(overall),
    }
    return render(request, "student/grades.html", context)


@role_required("student")
def student_calendar(request):
    user = request.user
    today = timezone.localdate()
    year, month = utils.parse_month(request.GET.get("month"), (today.year, today.month))

    selected = utils.parse_iso_date(request.GET.get("day"))
    if selected is None or (selected.year, selected.month) != (year, month):
        selected = today if (today.year, today.month) == (year, month) else date(year, month, 1)

    month_start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])
    month_events = student_events(user, start=month_start, end=month_end)
    event_days = {e["date"] for e in month_events}

    prev_y, prev_m = utils.month_shift(year, month, -1)
    next_y, next_m = utils.month_shift(year, month, 1)

    context = {
        "month_label": f"{utils.MESES_NOME[month - 1]} {year}",
        "month_value": f"{year}-{month:02d}",
        "prev_month": f"{prev_y}-{prev_m:02d}",
        "next_month": f"{next_y}-{next_m:02d}",
        "selected_day": selected.isoformat(),
        "selected_date_label": selected.strftime("%d/%m/%Y"),
        "calendar_weeks": utils.build_calendar_weeks(year, month, event_days, selected),
        "selected_date_events": [decorate_event(e) for e in month_events if e["date"] == selected],
        "upcoming_events": [decorate_event(e) for e in student_events(user, start=today)[:8]],
    }
    return render(request, "student/calendar.html", context)


@role_required("student")
def student_activities(request):
    rows = student_activity_rows(request.user)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("pending", "completed", "overdue")}
    context = {
        "activities": rows,
        "status_tabs": [("all", "Todas"), ("pending", "Pendentes"), ("completed", "Concluídas"), ("overdue", "Atrasadas")],
        "total_count": len(rows),
        "pending_count": counts["pending"],
        "completed_count": counts["completed"],
        "overdue_count": counts["overdue"],
        "completion_rate": round(counts["completed"] / len(rows) * 100) if rows else 0,
    }
    return render(request, "student/activities.html", context)


@role_required("student")
def student_submit_activity(request, activity_id):
    user = request.user
    activity = get_object_or_404(
        Activity.objects.select_related("subject").prefetch_related("attachments"),
        pk=activity_id, school_class=user.profile.school_class,
    )
    submission = Submission.objects.filter(activity=activity, student=user).first()

    blocked = None
    if submission and submission.grade is not None:
        blocked = "Este trabalho já foi corrigido e não pode mais ser alterado."
    elif not submission and activity.due_date < timezone.localdate():
        blocked = "O prazo de entrega desta atividade já terminou."

    if request.method == "POST":
        if blocked:
            messages.error(request, blocked)
            return redirect("student_activities")
        upload = request.FILES.get("file")
        if upload is None:
            messages.error(request, "Selecione o arquivo do trabalho.")
            return redirect("student_submit_activity", activity_id=activity.id)
        problem = validate_upload(upload)
        if problem:
            messages.error(request, problem)
            return redirect("student_submit_activity", activity_id=activity.id)

        comment = (request.POST.get("comment") or "").strip()[:2000]
        try:
            if submission:
                old_name = submission.file.name
                submission.file = upload
                submission.original_name = upload.name[:255]
                submission.comment = comment
                submission.submitted_at = timezone.now()
                submission.save()
                submission.file.storage.delete(old_name)
            else:
                Submission.objects.create(
                    activity=activity, student=user, file=upload,
                    original_name=upload.name[:255], comment=comment,
                )
        except IntegrityError:
            messages.error(request, "Não foi possível registrar a entrega. Tente novamente.")
            return redirect("student_activities")
        log_event(request, "Trabalho enviado", f"{activity.title} ({activity.subject.name})", SystemLog.SUCCESS)
        messages.success(request, "Trabalho enviado com sucesso!")
        return redirect("student_activities")

    context = {
        "activity": {
            "id": activity.id,
            "title": activity.title,
            "subject": activity.subject.name,
            "description": activity.description,
            "due_date_label": utils.fmt_date_br(activity.due_date),
            "points": activity.points,
            "attachments": [
                {"name": a.original_name, "url": reverse("download_attachment", args=[a.id])}
                for a in activity.attachments.all()
            ],
        },
        "submission": (
            {
                "name": submission.original_name,
                "url": reverse("download_submission", args=[submission.id]),
                "when": timezone.localtime(submission.submitted_at).strftime("%d/%m/%Y %H:%M"),
                "comment": submission.comment,
            }
            if submission else None
        ),
        "blocked": blocked,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
    }
    return render(request, "student/submit_activity.html", context)


# ---------------------------------------------------------------------------
# Anotações (CRUD)
# ---------------------------------------------------------------------------
@role_required("student")
def student_notes(request):
    notes = StudentNote.objects.filter(student=request.user)
    context = {
        "notes": [
            {
                "id": n.id, "title": n.title, "subject": n.subject, "content": n.content,
                "color": n.color, "date": utils.fmt_date_br(timezone.localtime(n.updated_at).date()),
            }
            for n in notes
        ]
    }
    return render(request, "student/notes.html", context)


@role_required("student")
@require_POST
def student_save_note(request):
    title = (request.POST.get("title") or "").strip()[:120]
    subject = (request.POST.get("subject") or "").strip()[:80]
    content = (request.POST.get("content") or "").strip()[:10000]
    color = request.POST.get("color")
    if color not in NOTE_COLORS:
        color = NOTE_COLORS[0]
    if not (title and subject and content):
        messages.error(request, "Preencha título, matéria e conteúdo.")
        return redirect("student_notes")

    note_id = (request.POST.get("note_id") or "").strip()
    if note_id:
        if not note_id.isdigit():
            messages.error(request, "Anotação inválida.")
            return redirect("student_notes")
        note = get_object_or_404(StudentNote, pk=int(note_id), student=request.user)
        note.title, note.subject, note.content, note.color = title, subject, content, color
        note.save()
        messages.success(request, "Anotação atualizada!")
    else:
        StudentNote.objects.create(student=request.user, title=title, subject=subject, content=content, color=color)
        messages.success(request, "Anotação criada!")
    return redirect("student_notes")


@role_required("student")
@require_POST
def student_delete_note(request, note_id):
    note = get_object_or_404(StudentNote, pk=note_id, student=request.user)
    note.delete()
    messages.success(request, "Anotação excluída.")
    return redirect("student_notes")
