from .admin_panel import (  # noqa: F401
    admin_create_user, admin_dashboard, admin_delete_user, admin_export_logs, admin_logs,
    admin_run_backup, admin_save_settings, admin_settings, admin_toggle_user_status, admin_users,
)
from .auth import login_view, logout_view, magic_login  # noqa: F401
from .files import download_attachment, download_submission  # noqa: F401
from .onboarding import register_confirm, register_school, register_sent  # noqa: F401
from .student import (  # noqa: F401
    student_activities, student_calendar, student_dashboard, student_delete_note, student_grades,
    student_notes, student_save_note, student_submit_activity,
)
from .teacher import (  # noqa: F401
    teacher_activities, teacher_activity_submissions, teacher_add_note, teacher_create_activity,
    teacher_dashboard, teacher_export_grades, teacher_grade_submissions, teacher_grades,
    teacher_save_grades, teacher_students,
)
