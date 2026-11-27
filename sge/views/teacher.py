"""Área do Professor."""
import csv
import json
from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .. import utils
from ..decorators import role_required
from ..models import (
    Activity, ActivityAttachment, Assessment, Grade, Profile, ScheduleEntry, Submission,
    SystemLog, TeacherNote, TeachingAssignment,
)
from ..services import (
    active_students, assessments_of, assignments_of, class_stats_from_rows, class_subject_matrix,
    display_name, ensure_default_assessments, log_event, overall_averages, students_of, time_ago,
    validate_upload,
)

MAX_ATTACHMENTS = 5


def _class_averages(teacher):
    """{nome_da_turma: média} considerando só as matérias que este professor leciona."""
    rows = Grade.objects.filter(assessment__in=assessments_of(teacher)).values_list(
        "student_id", "assessment__school_class__name", "assessment__subject_id", "value", "assessment__weight"
    )
    grouped = defaultdict(list)
    for student_id, class_name, subject_id, value, weight in rows:
        grouped[(class_name, subject_id, student_id)].append((float(value), weight))
    per_class = defaultdict(list)
    for (class_name, _subject, _student), pairs in grouped.items():
        per_class[class_name].append(utils.weighted_average(pairs))
    return {name: utils.round1(utils.mean(values)) for name, values in per_class.items()}


@role_required("teacher")
def teacher_dashboard(request):
    teacher = request.user
    today = timezone.localdate()
    assignments = list(assignments_of(teacher))
    students = list(students_of(teacher))
    students_per_class = defaultdict(int)
    for s in students:
        students_per_class[s.profile.school_class_id] += 1

    class_averages = _class_averages(teacher)
    awaiting = Submission.objects.filter(activity__teacher=teacher, grade__isnull=True).count()

    stats = [
        {"label": "Total de Alunos", "value": len(students), "icon": "users", "color": "text-blue-600"},
        {"label": "Atividades Pendentes", "value": awaiting, "icon": "file_text", "color": "text-orange-600"},
        {"label": "Avaliações Criadas", "value": assessments_of(teacher).count(), "icon": "book_open", "color": "text-green-600"},
        {"label": "Média das Turmas", "value": utils.fmt_num(utils.mean(list(class_averages.values()))),
         "icon": "trending_up", "color": "text-purple-600"},
    ]

    recent = Submission.objects.filter(activity__teacher=teacher).select_related("student", "activity__subject")[:5]
    recent_submissions = [
        {
            "student": display_name(s.student),
            "initials": utils.initials(display_name(s.student)),
            "activity": s.activity.title,
            "subject": s.activity.subject.name,
            "time": time_ago(s.submitted_at),
        }
        for s in recent
    ]

    entries = (
        ScheduleEntry.objects.filter(assignment__teacher=teacher, weekday=today.weekday())
        .select_related("assignment__school_class", "assignment__subject")
        .order_by("start_time")
    )
    upcoming_classes = [
        {
            "class_name": e.assignment.school_class.name,
            "subject": e.assignment.subject.name,
            "time": f"{e.start_time:%H:%M} - {e.end_time:%H:%M}",
            "students": students_per_class.get(e.assignment.school_class_id, 0),
        }
        for e in entries
    ]

    to_grade = (
        Activity.objects.filter(teacher=teacher)
        .select_related("school_class", "subject")
        .annotate(total=Count("submissions"), corrected=Count("submissions", filter=Q(submissions__grade__isnull=False)))
        .filter(total__gt=F("corrected"))
        .order_by("due_date")[:5]
    )
    pending_grades = [
        {
            "activity": f"{a.title} - {a.school_class.name}",
            "subject": a.subject.name,
            "corrected": a.corrected,
            "total": a.total,
            "percent": utils.percent(a.corrected, a.total),
        }
        for a in to_grade
    ]

    context = {
        "stats": stats,
        "recent_submissions": recent_submissions,
        "upcoming_classes": upcoming_classes,
        "pending_grades": pending_grades,
        "class_average_json": json.dumps([{"name": n, "average": v} for n, v in sorted(class_averages.items())]),
        "has_assignments": bool(assignments),
    }
    return render(request, "teacher/dashboard.html", context)


# ---------------------------------------------------------------------------
# Alunos
# ---------------------------------------------------------------------------
@role_required("teacher")
def teacher_students(request):
    teacher = request.user
    students = list(students_of(teacher))
    averages = overall_averages([s.id for s in students])
    notes = defaultdict(list)
    for note in TeacherNote.objects.filter(teacher=teacher, student_id__in=[s.id for s in students]):
        notes[note.student_id].append(note.text)

    rows = []
    for s in students:
        name = display_name(s)
        rows.append(
            {
                "id": s.id,
                "name": name,
                "initials": utils.initials(name),
                "class_name": s.profile.school_class.name,
                "average": averages.get(s.id),
                "attendance": int(round(float(s.profile.attendance))),
                "notes": notes[s.id],
            }
        )
    turmas = sorted({a.school_class.name for a in assignments_of(teacher)})
    return render(request, "teacher/students.html", {"students": rows, "turmas": turmas})


@role_required("teacher")
@require_POST
def teacher_add_note(request, student_id):
    student = get_object_or_404(students_of(request.user), pk=student_id)
    text = (request.POST.get("note") or "").strip()[:2000]
    if not text:
        messages.error(request, "Escreva a anotação antes de salvar.")
    else:
        TeacherNote.objects.create(teacher=request.user, student=student, text=text)
        messages.success(request, "Anotação adicionada com sucesso!")
    return redirect("teacher_students")


# ---------------------------------------------------------------------------
# Atividades
# ---------------------------------------------------------------------------
@role_required("teacher")
def teacher_activities(request):
    teacher = request.user
    assignments = list(assignments_of(teacher))
    student_counts = dict(
        Profile.objects.filter(role=Profile.STUDENT, user__is_active=True, school_class__isnull=False)
        .values("school_class_id").annotate(n=Count("id")).values_list("school_class_id", "n")
    )
    activities = (
        Activity.objects.filter(teacher=teacher)
        .select_related("school_class", "subject")
        .prefetch_related("attachments")
        .annotate(sub_count=Count("submissions"))
    )
    rows = []
    for a in activities:
        total = student_counts.get(a.school_class_id, 0)
        rows.append(
            {
                "id": a.id,
                "title": a.title,
                "subject": a.subject.name,
                "class_name": a.school_class.name,
                "due_date": a.due_date,
                "points": a.points,
                "submissions": a.sub_count,
                "total_students": total,
                "submission_rate": round(a.sub_count / total * 100) if total else 0,
                "attachments": [
                    {"name": att.original_name, "url": reverse("download_attachment", args=[att.id])}
                    for att in a.attachments.all()
                ],
            }
        )
    classes = sorted({(a.school_class_id, a.school_class.name) for a in assignments}, key=lambda c: c[1])
    subjects = sorted({(a.subject_id, a.subject.name) for a in assignments}, key=lambda s: s[1])
    context = {
        "activities": rows,
        "classes": [{"id": i, "name": n} for i, n in classes],
        "subjects": [{"id": i, "name": n} for i, n in subjects],
    }
    return render(request, "teacher/activities.html", context)


@role_required("teacher")
@require_POST
def teacher_create_activity(request):
    teacher = request.user
    title = (request.POST.get("title") or "").strip()[:150]
    description = (request.POST.get("description") or "").strip()
    due_date = utils.parse_iso_date(request.POST.get("due_date"))
    class_id, subject_id = request.POST.get("school_class", ""), request.POST.get("subject", "")

    try:
        points = int(request.POST.get("points", ""))
    except ValueError:
        points = None

    if not (title and description and due_date and points is not None and 0 <= points <= 1000):
        messages.error(request, "Preencha todos os campos obrigatórios corretamente.")
        return redirect("teacher_activities")
    if not (class_id.isdigit() and subject_id.isdigit()):
        messages.error(request, "Selecione a turma e a matéria.")
        return redirect("teacher_activities")
    assignment = TeachingAssignment.objects.filter(
        teacher=teacher, school_class_id=int(class_id), subject_id=int(subject_id)
    ).select_related("school_class", "subject").first()
    if assignment is None:
        messages.error(request, "Você não leciona essa matéria nessa turma.")
        return redirect("teacher_activities")

    files = request.FILES.getlist("attachments")
    if len(files) > MAX_ATTACHMENTS:
        messages.error(request, f"Envie no máximo {MAX_ATTACHMENTS} anexos.")
        return redirect("teacher_activities")
    for f in files:
        problem = validate_upload(f)
        if problem:
            messages.error(request, problem)
            return redirect("teacher_activities")

    with transaction.atomic():
        activity = Activity.objects.create(
            teacher=teacher, school_class=assignment.school_class, subject=assignment.subject,
            title=title, description=description, due_date=due_date, points=points,
        )
        for f in files:
            ActivityAttachment.objects.create(activity=activity, file=f, original_name=f.name[:255])

    log_event(request, "Atividade criada", f"{title} — {assignment.school_class.name} ({assignment.subject.name})", SystemLog.SUCCESS)
    messages.success(request, "Atividade criada com sucesso!")
    return redirect("teacher_activities")


@role_required("teacher")
def teacher_activity_submissions(request, activity_id):
    activity = get_object_or_404(
        Activity.objects.select_related("school_class", "subject"), pk=activity_id, teacher=request.user
    )
    students = list(active_students(profile__school_class=activity.school_class))
    subs = {s.student_id: s for s in activity.submissions.all()}
    rows = []
    for st in students:
        sub = subs.get(st.id)
        name = display_name(st)
        rows.append(
            {
                "name": name,
                "initials": utils.initials(name),
                "submission_id": sub.id if sub else None,
                "file_name": sub.original_name if sub else "",
                "file_url": reverse("download_submission", args=[sub.id]) if sub else "",
                "when": timezone.localtime(sub.submitted_at).strftime("%d/%m/%Y %H:%M") if sub else "",
                "late": bool(sub and timezone.localtime(sub.submitted_at).date() > activity.due_date),
                "comment": sub.comment if sub else "",
                "grade": (f"{sub.grade:.2f}".rstrip("0").rstrip(".") if sub and sub.grade is not None else ""),
                "feedback": sub.feedback if sub else "",
            }
        )
    delivered = sum(1 for r in rows if r["submission_id"])
    graded = sum(1 for r in rows if r["grade"] != "")
    context = {
        "activity": {
            "id": activity.id, "title": activity.title, "subject": activity.subject.name,
            "class_name": activity.school_class.name, "due_date": activity.due_date, "points": activity.points,
        },
        "rows": rows,
        "delivered": delivered,
        "graded": graded,
        "total": len(rows),
    }
    return render(request, "teacher/submissions.html", context)


@role_required("teacher")
@require_POST
def teacher_grade_submissions(request, activity_id):
    activity = get_object_or_404(Activity, pk=activity_id, teacher=request.user)
    errors, saved = 0, 0
    with transaction.atomic():
        for sub in activity.submissions.all():
            raw_grade = request.POST.get(f"grade__{sub.id}")
            if raw_grade is None:
                continue
            try:
                value = utils.parse_decimal(raw_grade)
            except ValueError:
                errors += 1
                continue
            if value is not None and not (Decimal(0) <= value <= Decimal(activity.points)):
                errors += 1
                continue
            sub.grade = value.quantize(Decimal("0.01")) if value is not None else None
            sub.graded_at = timezone.now() if value is not None else None
            sub.feedback = (request.POST.get(f"feedback__{sub.id}") or "").strip()[:2000]
            sub.save(update_fields=["grade", "graded_at", "feedback"])
            saved += 1
    if errors:
        messages.error(request, f"{errors} nota(s) inválida(s) foram ignoradas (use valores entre 0 e {activity.points}).")
    if saved:
        log_event(request, "Entregas corrigidas", f"{activity.title} — {saved} nota(s) salva(s)", SystemLog.SUCCESS)
        messages.success(request, "Correções salvas com sucesso!")
    return redirect("teacher_activity_submissions", activity_id=activity.id)


# ---------------------------------------------------------------------------
# Lançamento de notas
# ---------------------------------------------------------------------------
def _pick_assignment(teacher, class_name, subject_name):
    """Devolve (turmas, matérias, assignment escolhido) respeitando o que o professor leciona."""
    assignments = list(assignments_of(teacher))
    turmas = sorted({a.school_class.name for a in assignments})
    if not turmas:
        return [], [], None
    class_name = class_name if class_name in turmas else turmas[0]
    subjects = sorted({a.subject.name for a in assignments if a.school_class.name == class_name})
    subject_name = subject_name if subject_name in subjects else subjects[0]
    chosen = next(a for a in assignments if a.school_class.name == class_name and a.subject.name == subject_name)
    return turmas, subjects, chosen


@role_required("teacher")
def teacher_grades(request):
    turmas, materias, chosen = _pick_assignment(request.user, request.GET.get("turma"), request.GET.get("materia"))
    context = {"turmas": turmas, "materias": materias, "selected_class": "", "selected_subject": "",
               "assessments": [], "students": [], "class_stats": {"total": 0, "class_average": "-", "approved": 0, "recovery": 0}}
    if chosen is not None:
        ensure_default_assessments(chosen.school_class, chosen.subject)
        assessments, rows = class_subject_matrix(chosen.school_class, chosen.subject)
        context.update(
            selected_class=chosen.school_class.name,
            selected_subject=chosen.subject.name,
            assessments=[{"id": a.id, "name": a.name, "weight": a.weight} for a in assessments],
            students=rows,
            class_stats=class_stats_from_rows(rows),
        )
    return render(request, "teacher/grades.html", context)


@role_required("teacher")
@require_POST
def teacher_save_grades(request):
    class_name, subject_name = request.POST.get("turma", ""), request.POST.get("materia", "")
    _, _, chosen = _pick_assignment(request.user, class_name, subject_name)
    if chosen is None or chosen.school_class.name != class_name or chosen.subject.name != subject_name:
        messages.error(request, "Turma ou matéria inválida.")
        return redirect("teacher_grades")

    assessment_ids = set(Assessment.objects.filter(school_class=chosen.school_class, subject=chosen.subject).values_list("id", flat=True))
    student_ids = set(active_students(profile__school_class=chosen.school_class).values_list("id", flat=True))
    saved, invalid = 0, 0
    with transaction.atomic():
        for key, raw in request.POST.items():
            if not key.startswith("grade__"):
                continue
            try:
                _, sid, aid = key.split("__")
                sid, aid = int(sid), int(aid)
            except ValueError:
                continue
            if sid not in student_ids or aid not in assessment_ids:
                continue
            try:
                value = utils.parse_decimal(raw)
            except ValueError:
                invalid += 1
                continue
            if value is None:
                Grade.objects.filter(student_id=sid, assessment_id=aid).delete()
                continue
            if not (Decimal(0) <= value <= Decimal(10)):
                invalid += 1
                continue
            Grade.objects.update_or_create(student_id=sid, assessment_id=aid, defaults={"value": value.quantize(Decimal("0.01"))})
            saved += 1

    if invalid:
        messages.error(request, f"{invalid} nota(s) inválida(s) foram ignoradas (use valores de 0 a 10).")
    log_event(request, "Notas lançadas", f"{subject_name} — {class_name} ({saved} nota(s))", SystemLog.SUCCESS)
    messages.success(request, "Notas salvas com sucesso!")
    return redirect(f"{reverse('teacher_grades')}?{urlencode({'turma': class_name, 'materia': subject_name})}")


@role_required("teacher")
def teacher_export_grades(request):
    _, _, chosen = _pick_assignment(request.user, request.GET.get("turma"), request.GET.get("materia"))
    if chosen is None:
        messages.error(request, "Você ainda não está vinculado a nenhuma turma.")
        return redirect("teacher_grades")

    assessments, rows = class_subject_matrix(chosen.school_class, chosen.subject)
    filename = slugify(f"notas-{chosen.subject.name}-{chosen.school_class.name}") or "notas"
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    response.write("\ufeff")  # BOM: o Excel abre com acentos corretos
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Aluno"] + [f"{a.name} (peso {a.weight})" for a in assessments] + ["Média", "Situação"])
    labels = {"approved": "Aprovado", "recovery": "Recuperação", "failed": "Reprovado", None: ""}
    for r in rows:
        writer.writerow(
            [r["name"]]
            + [(r["grades"][a.id] or "").replace(".", ",") for a in assessments]
            + [r["average_display"].replace("-", ""), labels[r["status"]]]
        )
    log_event(request, "Notas exportadas", f"{chosen.subject.name} — {chosen.school_class.name}", SystemLog.INFO)
    return response
