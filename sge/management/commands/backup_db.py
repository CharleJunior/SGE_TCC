from django.core.management.base import BaseCommand, CommandError

from sge import backup
from sge.models import SchoolSettings


class Command(BaseCommand):
    help = "Gera um backup do PostgreSQL (pg_dump) na pasta de backups. Use no Agendador de Tarefas / cron."

    def add_arguments(self, parser):
        parser.add_argument(
            "--scheduled", action="store_true",
            help="Só executa se 'Backup automático' estiver ligado em Configurações > Backup.",
        )

    def handle(self, *args, **options):
        if options["scheduled"] and not SchoolSettings.load().auto_backup:
            self.stdout.write("Backup automático desligado nas configurações. Nada a fazer.")
            return
        ok, message = backup.run_backup()
        if not ok:
            raise CommandError(message)
        self.stdout.write(self.style.SUCCESS(message))
