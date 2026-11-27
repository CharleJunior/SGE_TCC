"""Modelos do SGE.

Usuários usam o `User` padrão do Django (username = e-mail, sem senha: o acesso é por
Magic Link). O papel (aluno/professor/admin) fica no `Profile`.
"""
import datetime
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone


# ---------------------------------------------------------------------------
# Estrutura escolar
# ---------------------------------------------------------------------------
class SchoolClass(models.Model):
    name = models.CharField("Turma", max_length=50, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Turma"
        verbose_name_plural = "Turmas"

    def __str__(self):
        return self.name


class Subject(models.Model):
    name = models.CharField("Matéria", max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Matéria"
        verbose_name_plural = "Matérias"

    def __str__(self):
        return self.name


class Profile(models.Model):
    STUDENT, TEACHER, ADMIN = "student", "teacher", "admin"
    ROLE_CHOICES = [(STUDENT, "Aluno"), (TEACHER, "Professor"), (ADMIN, "Administrador")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField("Tipo", max_length=10, choices=ROLE_CHOICES, default=STUDENT)
    school_class = models.ForeignKey(
        SchoolClass, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="students", verbose_name="Turma (somente alunos)",
    )
    attendance = models.DecimalField(
        "Frequência (%)", max_digits=5, decimal_places=2, default=Decimal("100.00"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )

    class Meta:
        verbose_name = "Perfil"
        verbose_name_plural = "Perfis"

    def __str__(self):
        return f"{self.user} ({self.get_role_display()})"


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile_for_new_user(sender, instance, created, **kwargs):
    """Todo usuário novo ganha um Profile (superusuário vira admin)."""
    if created:
        Profile.objects.get_or_create(
            user=instance,
            defaults={"role": Profile.ADMIN if instance.is_superuser else Profile.STUDENT},
        )


class TeachingAssignment(models.Model):
    """Professor X leciona a matéria Y na turma Z."""

    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teaching_assignments",
        limit_choices_to={"profile__role": "teacher"}, verbose_name="Professor",
    )
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="assignments", verbose_name="Turma")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assignments", verbose_name="Matéria")

    class Meta:
        unique_together = ("teacher", "school_class", "subject")
        ordering = ["school_class__name", "subject__name"]
        verbose_name = "Vínculo professor/turma/matéria"
        verbose_name_plural = "Vínculos professor/turma/matéria"

    def __str__(self):
        return f"{self.teacher} · {self.subject} · {self.school_class}"


class ScheduleEntry(models.Model):
    """Horário semanal de uma aula (aparece em 'Próximas Aulas' do professor)."""

    WEEKDAYS = [(0, "Segunda"), (1, "Terça"), (2, "Quarta"), (3, "Quinta"), (4, "Sexta"), (5, "Sábado"), (6, "Domingo")]

    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.CASCADE, related_name="schedule")
    weekday = models.PositiveSmallIntegerField("Dia da semana", choices=WEEKDAYS)
    start_time = models.TimeField("Início")
    end_time = models.TimeField("Fim")

    class Meta:
        ordering = ["weekday", "start_time"]
        verbose_name = "Horário de aula"
        verbose_name_plural = "Horários de aula"

    def __str__(self):
        return f"{self.get_weekday_display()} {self.start_time:%H:%M}-{self.end_time:%H:%M} · {self.assignment}"


# ---------------------------------------------------------------------------
# Avaliações e notas
# ---------------------------------------------------------------------------
class Assessment(models.Model):
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="assessments", verbose_name="Turma")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assessments", verbose_name="Matéria")
    name = models.CharField("Avaliação", max_length=80)
    weight = models.PositiveSmallIntegerField("Peso", default=1)
    date = models.DateField("Data", null=True, blank=True)
    position = models.PositiveSmallIntegerField("Ordem", default=0)

    class Meta:
        ordering = ["position", "id"]
        unique_together = ("school_class", "subject", "name")
        verbose_name = "Avaliação"
        verbose_name_plural = "Avaliações"

    def __str__(self):
        return f"{self.name} · {self.subject} · {self.school_class}"


class Grade(models.Model):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="grades")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="grades")
    value = models.DecimalField("Nota", max_digits=4, decimal_places=2, validators=[MinValueValidator(0), MaxValueValidator(10)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("assessment", "student")
        verbose_name = "Nota"
        verbose_name_plural = "Notas"

    def __str__(self):
        return f"{self.student} · {self.assessment} = {self.value}"


# ---------------------------------------------------------------------------
# Calendário
# ---------------------------------------------------------------------------
class Event(models.Model):
    EXAM, ASSIGNMENT, PRESENTATION, MEETING = "exam", "assignment", "presentation", "meeting"
    TYPE_CHOICES = [(EXAM, "Prova"), (ASSIGNMENT, "Trabalho"), (PRESENTATION, "Apresentação"), (MEETING, "Reunião")]

    title = models.CharField("Título", max_length=150)
    description = models.CharField("Descrição", max_length=255, blank=True)
    event_type = models.CharField("Tipo", max_length=15, choices=TYPE_CHOICES, default=EXAM)
    date = models.DateField("Data")
    school_class = models.ForeignKey(
        SchoolClass, null=True, blank=True, on_delete=models.CASCADE, related_name="events",
        verbose_name="Turma", help_text="Deixe vazio para valer para todas as turmas.",
    )

    class Meta:
        ordering = ["date", "id"]
        verbose_name = "Evento do calendário"
        verbose_name_plural = "Eventos do calendário"

    def __str__(self):
        return f"{self.title} ({self.date:%d/%m/%Y})"


# ---------------------------------------------------------------------------
# Atividades e entregas
# ---------------------------------------------------------------------------
def attachment_upload_path(instance, filename):
    ext = ("." + filename.rsplit(".", 1)[-1].lower())[:12] if "." in filename else ""
    return f"attachments/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"


def submission_upload_path(instance, filename):
    ext = ("." + filename.rsplit(".", 1)[-1].lower())[:12] if "." in filename else ""
    return f"submissions/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"


class Activity(models.Model):
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="activities")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="activities")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="activities")
    title = models.CharField("Título", max_length=150)
    description = models.TextField("Descrição")
    due_date = models.DateField("Prazo")
    points = models.PositiveSmallIntegerField("Pontos", default=10)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-due_date", "-id"]
        verbose_name = "Atividade"
        verbose_name_plural = "Atividades"

    def __str__(self):
        return f"{self.title} ({self.school_class})"


class ActivityAttachment(models.Model):
    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=attachment_upload_path)
    original_name = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.original_name


class Submission(models.Model):
    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    file = models.FileField(upload_to=submission_upload_path)
    original_name = models.CharField(max_length=255)
    comment = models.TextField(blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    grade = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    feedback = models.TextField(blank=True)
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("activity", "student")
        ordering = ["-submitted_at"]
        verbose_name = "Entrega"
        verbose_name_plural = "Entregas"

    def __str__(self):
        return f"{self.student} → {self.activity}"


# ---------------------------------------------------------------------------
# Anotações
# ---------------------------------------------------------------------------
NOTE_COLORS = [
    "bg-blue-50 border-blue-200", "bg-purple-50 border-purple-200", "bg-green-50 border-green-200",
    "bg-yellow-50 border-yellow-200", "bg-pink-50 border-pink-200", "bg-orange-50 border-orange-200",
]


class StudentNote(models.Model):
    """Anotação pessoal do aluno (tela 'Anotações')."""

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="personal_notes")
    title = models.CharField(max_length=120)
    subject = models.CharField(max_length=80)
    content = models.TextField()
    color = models.CharField(max_length=60, default=NOTE_COLORS[0])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "Anotação do aluno"
        verbose_name_plural = "Anotações dos alunos"

    def __str__(self):
        return self.title


class TeacherNote(models.Model):
    """Observação do professor sobre um aluno (modal 'Detalhes do Aluno')."""

    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notes_written")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notes_received")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Anotação do professor"
        verbose_name_plural = "Anotações dos professores"

    def __str__(self):
        return f"{self.teacher} sobre {self.student}"


# ---------------------------------------------------------------------------
# Logs, login por link e configurações
# ---------------------------------------------------------------------------
class SystemLog(models.Model):
    INFO, SUCCESS, WARNING, ERROR = "info", "success", "warning", "error"
    LEVEL_CHOICES = [(INFO, "Info"), (SUCCESS, "Sucesso"), (WARNING, "Aviso"), (ERROR, "Erro")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    user_label = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=150)
    details = models.TextField(blank=True)
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES, default=INFO, db_index=True)
    ip = models.CharField(max_length=45, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Log do sistema"
        verbose_name_plural = "Logs do sistema"

    def __str__(self):
        return f"[{self.level}] {self.action}"


class LoginToken(models.Model):
    """Token de uso único do Magic Link. Só o hash (SHA-256) fica no banco."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="login_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.CharField(max_length=45, blank=True)

    class Meta:
        verbose_name = "Token de login"
        verbose_name_plural = "Tokens de login"


class SchoolRegistration(models.Model):
    """Pedido de cadastro de escola, aguardando o responsável confirmar o e-mail.

    Nada é criado em User/Profile até a confirmação (evita contas com e-mail digitado errado).
    """

    token_hash = models.CharField(max_length=64, unique=True)
    school_name = models.CharField(max_length=150)
    academic_year = models.CharField(max_length=9)
    school_phone = models.CharField(max_length=30, blank=True)
    admin_name = models.CharField(max_length=150)
    admin_email = models.EmailField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.CharField(max_length=45, blank=True)

    class Meta:
        verbose_name = "Pedido de cadastro de escola"
        verbose_name_plural = "Pedidos de cadastro de escola"

    def __str__(self):
        return f"{self.school_name} ({self.admin_email})"


class SchoolSettings(models.Model):
    """Configurações gerais (uma única linha, pk=1)."""

    FREQUENCIES = [("hourly", "A cada hora"), ("daily", "Diariamente"), ("weekly", "Semanalmente"), ("monthly", "Mensalmente")]

    # Sistema
    school_name = models.CharField(max_length=150, default="Escola Municipal São Paulo")
    academic_year = models.CharField(max_length=9, default="2026")
    school_email = models.EmailField(default="contato@escola.com")
    school_phone = models.CharField(max_length=30, default="(11) 3456-7890")
    timezone = models.CharField(max_length=50, default="America/Sao_Paulo")
    # Notificações
    email_notifications = models.BooleanField(default=True)
    grade_alerts = models.BooleanField(default=True)
    activity_reminders = models.BooleanField(default=True)
    system_alerts = models.BooleanField(default=True)
    weekly_reports = models.BooleanField(default=False)
    # Segurança
    two_factor_auth = models.BooleanField(default=False)
    session_timeout = models.PositiveIntegerField(default=30)
    link_expiry = models.PositiveIntegerField(default=15)
    max_login_attempts = models.PositiveIntegerField(default=5)
    # Backup
    auto_backup = models.BooleanField(default=True)
    backup_frequency = models.CharField(max_length=10, choices=FREQUENCIES, default="daily")
    backup_time = models.TimeField(default=datetime.time(23, 0))
    retention_days = models.PositiveIntegerField(default=30)
    last_backup_at = models.DateTimeField(null=True, blank=True)
    last_backup_size = models.CharField(max_length=30, blank=True)
    last_backup_status = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Configurações da escola"
        verbose_name_plural = "Configurações da escola"

    def __str__(self):
        return "Configurações da escola"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
