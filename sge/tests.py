"""Testes de fumaça: rode com  python manage.py test  (usa um banco de teste separado)."""
import re
import tempfile

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Activity, Assessment, Grade, Profile, Submission

User = get_user_model()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SgeSmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command(
            "seed_demo", "--admin-email=admin@teste.com", "--teacher-email=prof@teste.com",
            "--student-email=aluno@teste.com", verbosity=0,
        )
        cls.admin = User.objects.get(email="admin@teste.com")
        cls.teacher = User.objects.get(email="prof@teste.com")
        cls.student = User.objects.get(email="aluno@teste.com")

    # -- telas ---------------------------------------------------------
    def _get_all(self, user, names):
        self.client.force_login(user)
        for name in names:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, f"{name} retornou {response.status_code}")

    def test_student_pages(self):
        self._get_all(self.student, ["student_dashboard", "student_grades", "student_calendar",
                                     "student_activities", "student_notes"])
        # navegação do calendário com parâmetros
        response = self.client.get(reverse("student_calendar"), {"month": "2026-02", "day": "2026-02-10"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse("student_calendar"), {"month": "lixo"}).status_code, 200)

    def test_teacher_pages(self):
        self._get_all(self.teacher, ["teacher_dashboard", "teacher_students", "teacher_activities", "teacher_grades"])
        activity = Activity.objects.filter(teacher=self.teacher).first()
        self.assertEqual(self.client.get(reverse("teacher_activity_submissions", args=[activity.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("teacher_export_grades")).status_code, 200)

    def test_admin_pages(self):
        self._get_all(self.admin, ["admin_dashboard", "admin_users", "admin_logs", "admin_settings"])
        self.assertEqual(self.client.get(reverse("admin_export_logs")).status_code, 200)

    # -- permissões ----------------------------------------------------
    def test_roles_are_isolated(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 302)

    # -- magic link ----------------------------------------------------
    def test_magic_link_flow(self):
        response = self.client.post(reverse("login"), {"email": "aluno@teste.com", "role": "student"})
        self.assertRedirects(response, reverse("login"))
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r"/entrar/[\w-]+/", mail.outbox[0].body).group(0)

        self.assertEqual(self.client.get(link).status_code, 200)            # só confirma, não consome
        self.assertNotIn("_auth_user_id", self.client.session)
        response = self.client.post(link)
        self.assertRedirects(response, reverse("student_dashboard"), fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)

        self.client.logout()
        self.assertEqual(self.client.post(link).status_code, 302)           # link já usado
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unknown_email_sends_nothing(self):
        self.client.post(reverse("login"), {"email": "ninguem@teste.com", "role": "student"})
        self.assertEqual(len(mail.outbox), 0)

    def test_wrong_role_sends_nothing(self):
        self.client.post(reverse("login"), {"email": "aluno@teste.com", "role": "admin"})
        self.assertEqual(len(mail.outbox), 0)

    # -- ações ---------------------------------------------------------
    def test_teacher_saves_grades(self):
        self.client.force_login(self.teacher)
        assessment = Assessment.objects.get(school_class__name="9º A", subject__name="Matemática", name="Trabalho 2")
        response = self.client.post(reverse("teacher_save_grades"), {
            "turma": "9º A", "materia": "Matemática", f"grade__{self.student.id}__{assessment.id}": "9,5",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(float(Grade.objects.get(student=self.student, assessment=assessment).value), 9.5)

    def test_activity_upload_and_submission(self):
        self.client.force_login(self.teacher)
        from .models import SchoolClass, Subject
        response = self.client.post(reverse("teacher_create_activity"), {
            "title": "Atividade de teste", "description": "Descrição", "due_date": "2099-01-01", "points": "10",
            "school_class": SchoolClass.objects.get(name="9º A").id, "subject": Subject.objects.get(name="Matemática").id,
            "attachments": SimpleUploadedFile("roteiro.pdf", b"%PDF-1.4 teste"),
        })
        self.assertEqual(response.status_code, 302)
        activity = Activity.objects.get(title="Atividade de teste")
        self.assertEqual(activity.attachments.count(), 1)

        self.client.force_login(self.student)
        attachment = activity.attachments.first()
        self.assertEqual(self.client.get(reverse("download_attachment", args=[attachment.id])).status_code, 200)
        self.client.post(reverse("student_submit_activity", args=[activity.id]), {
            "file": SimpleUploadedFile("trabalho.pdf", b"%PDF-1.4 aluno"), "comment": "ok",
        })
        submission = Submission.objects.get(activity=activity, student=self.student)
        self.assertEqual(self.client.get(reverse("download_submission", args=[submission.id])).status_code, 200)

        # o professor corrige
        self.client.force_login(self.teacher)
        self.client.post(reverse("teacher_grade_submissions", args=[activity.id]),
                         {f"grade__{submission.id}": "8,5", f"feedback__{submission.id}": "Bom trabalho"})
        submission.refresh_from_db()
        self.assertEqual(float(submission.grade), 8.5)

    def test_bad_upload_rejected(self):
        self.client.force_login(self.student)
        activity = Activity.objects.get(title="Lista de Exercícios - Derivadas")
        self.client.post(reverse("student_submit_activity", args=[activity.id]),
                         {"file": SimpleUploadedFile("virus.exe", b"MZ")})
        self.assertFalse(Submission.objects.filter(activity=activity, student=self.student).exists())

    def test_admin_creates_user(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_create_user"), {"name": "Novo Professor", "email": "novo@teste.com", "role": "teacher"})
        self.assertEqual(Profile.objects.get(user__email="novo@teste.com").role, "teacher")
        # email repetido não cria de novo
        self.client.post(reverse("admin_create_user"), {"name": "Outro", "email": "NOVO@teste.com", "role": "student"})
        self.assertEqual(User.objects.filter(email__iexact="novo@teste.com").count(), 1)

    def test_student_notes_crud(self):
        self.client.force_login(self.student)
        self.client.post(reverse("student_save_note"), {"title": "T", "subject": "S", "content": "C", "color": "bg-blue-50 border-blue-200"})
        note = self.student.personal_notes.get(title="T")
        self.client.post(reverse("student_save_note"), {"note_id": note.id, "title": "T2", "subject": "S", "content": "C"})
        note.refresh_from_db()
        self.assertEqual(note.title, "T2")
        self.client.post(reverse("student_delete_note", args=[note.id]))
        self.assertFalse(self.student.personal_notes.filter(pk=note.id).exists())


# ---------------------------------------------------------------------------
# Cadastro da escola (onboarding)
# ---------------------------------------------------------------------------
from .models import SchoolRegistration, SchoolSettings  # noqa: E402


@override_settings(SETUP_CODE="codigo-teste")
class SchoolRegistrationTests(TestCase):
    """Banco SEM seed: ainda não existe nenhum administrador."""

    DATA = {
        "school_name": "Escola Modelo", "academic_year": "2026", "school_phone": "(11) 99999-0000",
        "admin_name": "Maria Souza", "admin_email": "Diretoria@Escola.com", "setup_code": "codigo-teste",
    }

    def _register(self, **overrides):
        return self.client.post(reverse("register_school"), {**self.DATA, **overrides})

    def _confirm_link(self):
        return re.search(r"/cadastro/confirmar/[\w-]+/", mail.outbox[-1].body).group(0)

    def test_page_and_login_link_are_open_before_first_admin(self):
        self.assertContains(self.client.get(reverse("register_school")), "Cadastre sua escola")
        self.assertContains(self.client.get(reverse("login")), "Cadastrar minha escola")

    def test_full_flow_creates_admin_after_email_confirmation(self):
        response = self._register()
        self.assertRedirects(response, reverse("register_sent"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["diretoria@escola.com"])
        # antes de confirmar, nada foi criado
        self.assertFalse(Profile.objects.filter(role="admin").exists())

        link = self._confirm_link()
        self.assertEqual(self.client.get(link).status_code, 200)        # só mostra o botão
        self.assertFalse(Profile.objects.filter(role="admin").exists())

        response = self.client.post(link)
        self.assertRedirects(response, reverse("admin_dashboard"), fetch_redirect_response=False)
        admin = User.objects.get(email="diretoria@escola.com")
        self.assertEqual(admin.profile.role, "admin")
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertEqual(SchoolSettings.load().school_name, "Escola Modelo")
        self.assertContains(self.client.get(reverse("admin_dashboard")), "Primeiros passos")

    def test_registration_closes_after_first_admin(self):
        self._register()
        link = self._confirm_link()
        self.client.post(link)
        self.client.logout()
        self.assertRedirects(self.client.get(reverse("register_school")), reverse("login"), fetch_redirect_response=False)
        self.assertNotContains(self.client.get(reverse("login")), "Cadastrar minha escola")
        # o mesmo link não funciona de novo
        self.assertEqual(self.client.post(link).status_code, 302)
        self.assertEqual(Profile.objects.filter(role="admin").count(), 1)

    def test_second_pending_registration_cannot_create_second_admin(self):
        self._register(admin_email="primeiro@escola.com")
        first_link = self._confirm_link()
        self._register(admin_email="segundo@escola.com")
        second_link = self._confirm_link()
        self.client.post(first_link)
        self.client.logout()
        self.client.post(second_link)
        self.assertEqual(list(Profile.objects.filter(role="admin").values_list("user__email", flat=True)), ["primeiro@escola.com"])

    def test_wrong_setup_code_is_rejected(self):
        response = self._register(setup_code="errado")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(SchoolRegistration.objects.count(), 0)

    def test_invalid_fields_are_rejected(self):
        for bad in ({"admin_email": "nao-e-email"}, {"academic_year": "abc"}, {"school_name": "ab"}, {"admin_name": ""}):
            self.assertEqual(self._register(**bad).status_code, 400, bad)
        self.assertEqual(SchoolRegistration.objects.count(), 0)

    def test_rate_limit_per_ip(self):
        for _ in range(5):
            self.assertEqual(self._register().status_code, 302)
        self.assertEqual(self._register().status_code, 400)
        self.assertEqual(len(mail.outbox), 5)

    def test_closed_when_admin_already_exists(self):
        User.objects.create_user("admin@x.com", "admin@x.com").profile  # signal cria Profile
        Profile.objects.filter(user__email="admin@x.com").update(role="admin")
        self.assertRedirects(self.client.get(reverse("register_school")), reverse("login"), fetch_redirect_response=False)
        self.assertEqual(self._register().status_code, 302)               # redireciona para o login, sem criar
        self.assertEqual(SchoolRegistration.objects.count(), 0)

    @override_settings(SETUP_CODE="")
    def test_disabled_in_production_without_setup_code(self):
        response = self.client.get(reverse("register_school"))
        self.assertContains(response, "desativado")
        self.assertEqual(len(mail.outbox), 0)
