"""Backup do PostgreSQL com pg_dump (usado pela tela de Configurações e pelo comando backup_db)."""
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from . import utils
from .models import SchoolSettings


def find_pg_dump():
    return settings.PG_DUMP_PATH or shutil.which("pg_dump")


def run_backup():
    """Gera backups/backup_AAAAMMDD_HHMMSS.dump. Retorna (ok, mensagem)."""
    pg_dump = find_pg_dump()
    if not pg_dump:
        return False, "pg_dump não encontrado. Instale o cliente do PostgreSQL ou defina PG_DUMP_PATH no .env."

    db = settings.DATABASES["default"]
    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"backup_{timezone.localtime():%Y%m%d_%H%M%S}.dump"

    command = [pg_dump, "-h", str(db["HOST"] or "localhost"), "-p", str(db["PORT"] or "5432"),
               "-U", db["USER"], "-F", "c", "-f", str(target), db["NAME"]]
    env = dict(os.environ, PGPASSWORD=db["PASSWORD"] or "")
    try:
        result = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Falha ao executar o pg_dump: {exc}"
    if result.returncode != 0:
        target.unlink(missing_ok=True)
        return False, f"pg_dump retornou erro: {(result.stderr or '').strip()[:300]}"

    cfg = SchoolSettings.load()
    cfg.last_backup_at = timezone.now()
    cfg.last_backup_size = utils.human_size(target.stat().st_size)
    cfg.last_backup_status = "Sucesso"
    cfg.save(update_fields=["last_backup_at", "last_backup_size", "last_backup_status"])
    removed = prune_old_backups(cfg.retention_days)
    extra = f" ({removed} backup(s) antigo(s) removido(s))" if removed else ""
    return True, f"Backup criado: {target.name} ({cfg.last_backup_size}){extra}"


def prune_old_backups(retention_days):
    limit = timezone.now() - timedelta(days=max(1, retention_days))
    removed = 0
    for path in Path(settings.BACKUP_DIR).glob("backup_*.dump"):
        modified = datetime.fromtimestamp(path.stat().st_mtime, tz=dt_timezone.utc)
        if modified < limit:
            path.unlink(missing_ok=True)
            removed += 1
    return removed
