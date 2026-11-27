"""Download protegido de anexos e entregas (os arquivos NÃO ficam acessíveis por URL pública)."""
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from ..models import ActivityAttachment, Submission
from ..services import get_role


def _open(field, filename):
    try:
        return FileResponse(field.open("rb"), as_attachment=True, filename=filename)
    except (FileNotFoundError, ValueError):
        raise Http404("Arquivo não encontrado no servidor.")


@login_required
def download_attachment(request, pk):
    attachment = get_object_or_404(ActivityAttachment.objects.select_related("activity"), pk=pk)
    activity, user, role = attachment.activity, request.user, get_role(request.user)
    allowed = (
        role == "admin"
        or (role == "teacher" and activity.teacher_id == user.id)
        or (role == "student" and user.profile.school_class_id == activity.school_class_id)
    )
    if not allowed:
        raise Http404
    return _open(attachment.file, attachment.original_name)


@login_required
def download_submission(request, pk):
    submission = get_object_or_404(Submission.objects.select_related("activity"), pk=pk)
    user, role = request.user, get_role(request.user)
    allowed = (
        role == "admin"
        or (role == "teacher" and submission.activity.teacher_id == user.id)
        or (role == "student" and submission.student_id == user.id)
    )
    if not allowed:
        raise Http404
    return _open(submission.file, submission.original_name)
