"""Admin nativo do Django (/admin/): cadastro da estrutura escolar."""
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .models import (
    Activity, ActivityAttachment, Assessment, Event, Grade, LoginToken, Profile, ScheduleEntry,
    SchoolClass, SchoolSettings, StudentNote, Subject, Submission, SystemLog, TeacherNote,
    TeachingAssignment,
)

User = get_user_model()
admin.site.site_header = "SGE — Cadastro de dados da escola"
admin.site.site_title = "SGE"
admin.site.index_title = "Turmas, matérias, vínculos e dados"


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    extra = 0


admin.site.unregister(User)


@admin.register(User)
class SgeUserAdmin(UserAdmin):
    inlines = [ProfileInline]
    list_display = ("email", "first_name", "last_name", "is_active", "is_staff")
    search_fields = ("email", "first_name", "last_name")

    def get_inline_instances(self, request, obj=None):
        # No cadastro novo o Profile é criado automaticamente (signal); edite depois.
        return super().get_inline_instances(request, obj) if obj else []




class ScheduleInline(admin.TabularInline):
    model = ScheduleEntry
    extra = 1


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "school_class", "subject")
    list_filter = ("school_class", "subject")
    inlines = [ScheduleInline]


@admin.register(SchoolClass)
class SchoolClassAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "school_class", "attendance")
    list_filter = ("role", "school_class")
    search_fields = ("user__email", "user__first_name", "user__last_name")


@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = ("name", "subject", "school_class", "weight", "date", "position")
    list_filter = ("school_class", "subject")


@admin.register(Grade)
class GradeAdmin(admin.ModelAdmin):
    list_display = ("student", "assessment", "value", "updated_at")
    list_filter = ("assessment__school_class", "assessment__subject")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "event_type", "date", "school_class")
    list_filter = ("event_type", "school_class")


class AttachmentInline(admin.TabularInline):
    model = ActivityAttachment
    extra = 0


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ("title", "school_class", "subject", "teacher", "due_date", "points")
    list_filter = ("school_class", "subject")
    inlines = [AttachmentInline]


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("activity", "student", "submitted_at", "grade")


@admin.register(SystemLog)
class SystemLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "level", "user_label", "action", "ip")
    list_filter = ("level",)
    search_fields = ("action", "details", "user_label")


admin.site.register([StudentNote, TeacherNote, SchoolSettings, LoginToken])
