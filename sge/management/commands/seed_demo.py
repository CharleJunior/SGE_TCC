"""Cria dados de demonstração iguais aos das telas do protótipo (Figma).

Uso:
  python manage.py seed_demo --admin-email voce@gmail.com \
      --teacher-email voce+prof@gmail.com --student-email voce+aluno@gmail.com

(No Gmail, "voce+prof@gmail.com" e "voce+aluno@gmail.com" chegam na MESMA caixa de entrada,
então você consegue testar os 3 perfis com um só e-mail.)
Pode rodar várias vezes: não duplica registros.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from sge.models import (
    Activity, ActivityAttachment, Assessment, Event, Grade, Profile, ScheduleEntry, SchoolClass,
    SchoolSettings, StudentNote, Subject, Submission, SystemLog, TeacherNote, TeachingAssignment,
)

User = get_user_model()

CLASSES = ["9º A", "8º B", "9º C"]
SUBJECTS = ["Matemática", "Física", "Química", "Biologia", "Português", "História"]

# nome, turma, frequência
STUDENTS = {
    "ana": ("Ana Silva", "9º A", 95), "bruno": ("Bruno Costa", "9º A", 88),
    "carla": ("Carla Santos", "9º A", 98), "joao": ("João Santos", "9º A", 91),
    "maria": ("Maria Costa", "9º A", 94), "daniel": ("Daniel Oliveira", "8º B", 82),
    "eduarda": ("Eduarda Lima", "8º B", 96), "pedro": ("Pedro Oliveira", "8º B", 89),
    "felipe": ("Felipe Mendes", "9º C", 90), "gabriela": ("Gabriela Rocha", "9º C", 93),
}
ANA_GRADES = {
    "Matemática": [7.5, 8.0, 8.5], "Português": [9.0, 8.5, 9.0], "Física": [8.5, 8.5, 8.5],
    "Química": [9.0, 9.0, 9.0], "Biologia": [7.5, 7.5, 7.5], "História": [8.0, 8.5, 8.0],
}
BASE_MATH = {
    "bruno": [7, 7.5, 7.2], "carla": [9.5, 9, 9], "daniel": [6.5, 7, 6], "eduarda": [8, 8.5, 9],
    "joao": [7.8, 8, 7.5], "maria": [8.2, 8.8, 9], "pedro": [7, 6.5, 7.5],
    "felipe": [7.5, 8, 8], "gabriela": [8, 8.5, 8],
}
SHIFT = {"Matemática": 0, "Português": 0.4, "Física": -0.3, "Química": 0.2, "Biologia": -0.2, "História": 0.1}


class Command(BaseCommand):
    help = "Cria turmas, usuários, notas, atividades e eventos de demonstração."

    def add_arguments(self, parser):
        parser.add_argument("--admin-email", default="admin@escola.com")
        parser.add_argument("--teacher-email", default="prof.joao@escola.com")
        parser.add_argument("--student-email", default="ana.silva@escola.com")

    # -- helpers ---------------------------------------------------------
    def user(self, email, name, role, school_class=None, attendance=100):
        email = email.strip().lower()
        first, _, last = name.partition(" ")
        user, created = User.objects.get_or_create(
            username=email[:150], defaults={"email": email, "first_name": first, "last_name": last}
        )
        user.email, user.first_name, user.last_name, user.is_active = email, first, last, True
        if created:
            user.set_unusable_password()
        if role == "admin":
            user.is_staff = user.is_superuser = True
        user.save()
        Profile.objects.update_or_create(
            user=user, defaults={"role": role, "school_class": school_class, "attendance": Decimal(attendance)}
        )
        return user

    @staticmethod
    def file(name, text):
        return ContentFile(text.encode("utf-8"), name=name)

    # -- principal -------------------------------------------------------
    @transaction.atomic
    def handle(self, *args, **opts):
        emails = [opts["admin_email"].lower(), opts["teacher_email"].lower(), opts["student_email"].lower()]
        if len(set(emails)) != 3:
            raise CommandError("Use e-mails diferentes para admin, professor e aluno.")

        now = timezone.now()
        today = timezone.localdate()
        classes = {n: SchoolClass.objects.get_or_create(name=n)[0] for n in CLASSES}
        subjects = {n: Subject.objects.get_or_create(name=n)[0] for n in SUBJECTS}

        admin = self.user(opts["admin_email"], "Administrador SGE", "admin")
        joao = self.user(opts["teacher_email"], "João Silva", "teacher")
        marina = self.user("marina.souza@escola.com", "Marina Souza", "teacher")

        students = {}
        for key, (name, cls, att) in STUDENTS.items():
            email = opts["student_email"] if key == "ana" else f"{name.lower().replace(' ', '.').replace('ã', 'a')}@escola.com"
            students[key] = self.user(email, name, "student", classes[cls], att)

        # vínculos professor/turma/matéria
        def assign(teacher, cls, subj):
            return TeachingAssignment.objects.get_or_create(
                teacher=teacher, school_class=classes[cls], subject=subjects[subj])[0]

        math = [assign(joao, c, "Matemática") for c in CLASSES]
        assign(joao, "9º A", "Física")
        for s in ("Português", "História", "Química", "Biologia"):
            assign(marina, "9º A", s)

        # horários do João (segunda a sexta)
        for assignment, (start, end) in zip(math, [("08:00", "09:40"), ("10:00", "11:40"), ("14:00", "15:40")]):
            for weekday in range(5):
                ScheduleEntry.objects.get_or_create(
                    assignment=assignment, weekday=weekday, start_time=start, end_time=end)

        # avaliações e notas
        pairs = TeachingAssignment.objects.select_related("school_class", "subject")
        offsets = [-75, -60, -35, -14]
        for a in pairs:
            names = [("Prova 1", 3), ("Redação", 2), ("Prova 2", 3)] if a.subject.name == "Português" else \
                    [("Prova 1", 3), ("Trabalho 1", 2), ("Prova 2", 3), ("Trabalho 2", 2)]
            for pos, (n, w) in enumerate(names):
                Assessment.objects.get_or_create(
                    school_class=a.school_class, subject=a.subject, name=n,
                    defaults={"weight": w, "position": pos, "date": today + timedelta(days=offsets[pos])})
        for key, student in students.items():
            cls = student.profile.school_class
            for assessment in Assessment.objects.filter(school_class=cls):
                subj = assessment.subject.name
                if key == "ana":
                    values = ANA_GRADES.get(subj, [])
                else:
                    values = [min(10, max(0, round(v + SHIFT[subj], 1))) for v in BASE_MATH[key]]
                idx = assessment.position
                if idx < len(values):
                    Grade.objects.update_or_create(
                        student=student, assessment=assessment, defaults={"value": Decimal(str(values[idx]))})

        # calendário
        ev = lambda t, d, typ, desc, cls: Event.objects.get_or_create(  # noqa: E731
            title=t, date=today + timedelta(days=d), school_class=classes[cls] if cls else None,
            defaults={"event_type": typ, "description": desc})
        ev("Matemática", 5, "exam", "Capítulos 5 a 8", "9º A")
        ev("Português", 7, "assignment", "Análise literária", "9º A")
        ev("História", 10, "exam", "Era Vargas", "9º A")
        ev("Apresentação de Ciências", 12, "presentation", "Feira de ciências", "9º A")
        ev("Reunião de Pais", 14, "meeting", "Auditório principal, 19h", None)

        # atividades
        def activity(teacher, cls, subj, title, days, points, desc, attach=None):
            obj, created = Activity.objects.get_or_create(
                teacher=teacher, school_class=classes[cls], subject=subjects[subj], title=title,
                defaults={"due_date": today + timedelta(days=days), "points": points, "description": desc})
            if created and attach:
                ActivityAttachment.objects.create(
                    activity=obj, file=self.file(attach, f"Material de apoio — {title}\n"), original_name=attach)
            return obj

        derivadas = activity(joao, "9º A", "Matemática", "Lista de Exercícios - Derivadas", 3, 5,
                             "Resolver os exercícios 1 a 20 do capítulo 4.", "lista-derivadas.txt")
        fisica = activity(joao, "9º A", "Física", "Relatório Lab - Termodinâmica", -2, 8,
                          "Relatório do experimento de calor específico.")
        dom = activity(marina, "9º A", "Português", "Análise Literária - Dom Casmurro", 7, 10,
                       "Fazer uma análise completa da obra, incluindo contexto histórico e análise de personagens.",
                       "roteiro-analise.txt")
        activity(marina, "9º A", "História", "Pesquisa - Era Vargas", 9, 6, "Pesquisa de 2 páginas com fontes.")
        activity(marina, "9º A", "Química", "Exercícios de Estequiometria", -3, 5, "Lista de exercícios do capítulo 6.")
        bio = activity(marina, "9º A", "Biologia", "Questionário - Células", -10, 4, "Questionário sobre organelas.")
        grupo = activity(joao, "8º B", "Matemática", "Trabalho em Grupo", 4, 10, "Trabalho em grupos de 3 alunos.")
        activity(joao, "9º C", "Matemática", "Apresentação de Funções", 6, 10, "Apresentação de 10 minutos.")

        def submit(act, key, hours_ago, grade=None):
            student = students[key]
            if Submission.objects.filter(activity=act, student=student).exists():
                return
            Submission.objects.create(
                activity=act, student=student, original_name=f"entrega-{key}.txt",
                file=self.file(f"entrega-{key}.txt", f"Entrega de demonstração de {student.first_name}\n"),
                submitted_at=now - timedelta(hours=hours_ago), comment="",
                grade=Decimal(str(grade)) if grade is not None else None,
                graded_at=now if grade is not None else None)

        # entregas recentes (aparecem no painel do professor)
        submit(derivadas, "joao", 3); submit(derivadas, "maria", 5); submit(derivadas, "bruno", 24)
        # Física: 5 entregas, 3 corrigidas
        for key, hrs, g in [("ana", 72, 7.5), ("bruno", 70, 6.5), ("carla", 68, 8), ("joao", 66, None), ("maria", 60, None)]:
            submit(fisica, key, hrs, g)
        submit(bio, "ana", 24 * 12, 3.5)
        submit(grupo, "daniel", 30, 9); submit(grupo, "eduarda", 20)

        # anotações
        if not StudentNote.objects.filter(student=students["ana"]).exists():
            for title, subj, content, color in [
                ("Fórmulas de Física", "Física", "F = m × a\nE = m × c²\nP = m × v", "bg-blue-50 border-blue-200"),
                ("Verbos Irregulares", "Português", "Ser - fui, foi, fomos\nIr - vou, vai, vamos\nTer - tenho, tem, temos", "bg-purple-50 border-purple-200"),
                ("Datas Importantes", "História", "1889 - Proclamação da República\n1822 - Independência do Brasil\n1500 - Descobrimento", "bg-green-50 border-green-200"),
                ("Teorema de Pitágoras", "Matemática", "a² + b² = c²\nOnde c é a hipotenusa e a e b são os catetos", "bg-yellow-50 border-yellow-200"),
            ]:
                StudentNote.objects.create(student=students["ana"], title=title, subject=subj, content=content, color=color)
        for key, text in [("ana", "Aluna dedicada e participativa."), ("daniel", "Precisa de reforço em álgebra."),
                          ("bruno", "Bom desempenho, mas faltou em duas aulas.")]:
            TeacherNote.objects.get_or_create(teacher=joao, student=students[key], text=text)

        cfg = SchoolSettings.load()
        if not SystemLog.objects.exists():
            for hrs, level, action, details in [
                (30, "success", "Atividade criada", "Lista de Exercícios - Derivadas — 9º A (Matemática)"),
                (28, "info", "Login realizado", "João Silva entrou no sistema"),
                (20, "warning", "Tentativa de acesso", "Email não cadastrado ou perfil incorreto: teste@exemplo.com"),
                (5, "success", "Notas lançadas", "Matemática — 9º A (12 nota(s))"),
                (2, "info", "Usuário criado", "Pedro Oliveira (Aluno)"),
            ]:
                SystemLog.objects.create(user_label="Sistema", action=action, details=details, level=level,
                                         ip="127.0.0.1", created_at=now - timedelta(hours=hrs))

        self.stdout.write(self.style.SUCCESS("Dados de demonstração criados!"))
        self.stdout.write(f"  Admin:     {admin.email}\n  Professor: {joao.email}\n  Aluno:     {students['ana'].email}")
        self.stdout.write("Entre pela tela de login pedindo o link de acesso para um desses e-mails.")
