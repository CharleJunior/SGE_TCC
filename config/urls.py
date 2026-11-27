from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Admin nativo do Django: cadastro de turmas, matérias, vínculos de professores etc.
    path("admin/", admin.site.urls),
    # Telas do sistema (login, aluno, professor, painel admin)
    path("", include("sge.urls")),
]
