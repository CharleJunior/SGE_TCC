from django.urls import path

from . import views

urlpatterns = [
    # Acesso
    path("", views.login_view, name="login"),
    path("entrar/<str:token>/", views.magic_login, name="magic_login"),
    path("sair/", views.logout_view, name="logout"),

    # Cadastro da escola (primeiro acesso; fecha sozinho depois do 1º administrador)
    path("cadastro/", views.register_school, name="register_school"),
    path("cadastro/enviado/", views.register_sent, name="register_sent"),
    path("cadastro/confirmar/<str:token>/", views.register_confirm, name="register_confirm"),

    # Downloads protegidos
    path("arquivos/anexo/<int:pk>/", views.download_attachment, name="download_attachment"),
    path("arquivos/entrega/<int:pk>/", views.download_submission, name="download_submission"),

    # Aluno
    path("aluno/", views.student_dashboard, name="student_dashboard"),
    path("aluno/notas/", views.student_grades, name="student_grades"),
    path("aluno/calendario/", views.student_calendar, name="student_calendar"),
    path("aluno/atividades/", views.student_activities, name="student_activities"),
    path("aluno/atividades/<int:activity_id>/enviar/", views.student_submit_activity, name="student_submit_activity"),
    path("aluno/anotacoes/", views.student_notes, name="student_notes"),
    path("aluno/anotacoes/salvar/", views.student_save_note, name="student_save_note"),
    path("aluno/anotacoes/<int:note_id>/excluir/", views.student_delete_note, name="student_delete_note"),

    # Professor
    path("professor/", views.teacher_dashboard, name="teacher_dashboard"),
    path("professor/alunos/", views.teacher_students, name="teacher_students"),
    path("professor/alunos/<int:student_id>/anotacao/", views.teacher_add_note, name="teacher_add_note"),
    path("professor/atividades/", views.teacher_activities, name="teacher_activities"),
    path("professor/atividades/nova/", views.teacher_create_activity, name="teacher_create_activity"),
    path("professor/atividades/<int:activity_id>/entregas/", views.teacher_activity_submissions, name="teacher_activity_submissions"),
    path("professor/atividades/<int:activity_id>/entregas/salvar/", views.teacher_grade_submissions, name="teacher_grade_submissions"),
    path("professor/notas/", views.teacher_grades, name="teacher_grades"),
    path("professor/notas/salvar/", views.teacher_save_grades, name="teacher_save_grades"),
    path("professor/notas/exportar/", views.teacher_export_grades, name="teacher_export_grades"),

    # Admin (prefixo diferente de /admin/, que é o admin nativo do Django)
    path("admin-escola/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-escola/usuarios/", views.admin_users, name="admin_users"),
    path("admin-escola/usuarios/novo/", views.admin_create_user, name="admin_create_user"),
    path("admin-escola/usuarios/<int:user_id>/status/", views.admin_toggle_user_status, name="admin_toggle_user_status"),
    path("admin-escola/usuarios/<int:user_id>/excluir/", views.admin_delete_user, name="admin_delete_user"),
    path("admin-escola/logs/", views.admin_logs, name="admin_logs"),
    path("admin-escola/logs/exportar/", views.admin_export_logs, name="admin_export_logs"),
    path("admin-escola/configuracoes/", views.admin_settings, name="admin_settings"),
    path("admin-escola/configuracoes/salvar/", views.admin_save_settings, name="admin_save_settings"),
    path("admin-escola/configuracoes/backup/", views.admin_run_backup, name="admin_run_backup"),
]
