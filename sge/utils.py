"""Funções puras (sem Django) usadas pelas views: datas, médias, calendário."""
import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MESES_ABREV = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
MESES_NOME = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]

# Notas de corte (iguais às do design original)
MEDIA_APROVACAO = 7.0
MEDIA_RECUPERACAO = 5.0


def fmt_date_br(d):
    """date -> '25 Mai 2026'."""
    return f"{d.day:02d} {MESES_ABREV[d.month - 1]} {d.year}"


def initials(name):
    """'Ana Maria Silva' -> 'AS'."""
    parts = [p for p in (name or "").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def month_shift(year, month, delta):
    """Soma/subtrai meses: (2026, 1, -1) -> (2025, 12)."""
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def parse_month(value, fallback):
    """'2026-05' -> (2026, 5). Valor inválido -> fallback (tupla ano, mês)."""
    try:
        year_s, month_s = (value or "").split("-")
        year, month = int(year_s), int(month_s)
        if 1 <= month <= 12 and 1900 <= year <= 2200:
            return year, month
    except (ValueError, AttributeError):
        pass
    return fallback


def parse_iso_date(value):
    """'2026-05-20' -> date, ou None se inválido."""
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def build_calendar_weeks(year, month, event_days, selected):
    """Grade do mês (semana começando no domingo) para o template do calendário."""
    cal = calendar.Calendar(firstweekday=6)
    weeks = []
    for week in cal.monthdatescalendar(year, month):
        weeks.append(
            [
                {
                    "day": d.day,
                    "iso": d.isoformat(),
                    "in_month": d.month == month,
                    "has_event": d in event_days,
                    "is_selected": d == selected,
                }
                for d in week
            ]
        )
    return weeks


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def weighted_average(pairs):
    """[(nota, peso), ...] -> média ponderada (ou None se não houver peso)."""
    total_weight = sum(weight for _, weight in pairs)
    if not total_weight:
        return None
    return sum(value * weight for value, weight in pairs) / total_weight


def round1(value):
    """Arredonda para 1 casa, 'meio para cima' (7.95 -> 8.0), como um professor faria."""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def status_from_average(avg):
    """'approved' | 'recovery' | 'failed' | None (sem notas)."""
    if avg is None:
        return None
    if avg >= MEDIA_APROVACAO:
        return "approved"
    if avg >= MEDIA_RECUPERACAO:
        return "recovery"
    return "failed"


def percent(value, maximum=10):
    """Nota -> porcentagem inteira (0-100) para barras de progresso."""
    if value is None or not maximum:
        return 0
    return int(max(0, min(100, round(float(value) / float(maximum) * 100))))


def fmt_num(value, decimals=1):
    """8.25 -> '8,3'; None -> '-' (vírgula, padrão brasileiro)."""
    if value is None:
        return "-"
    return f"{round1(value) if decimals == 1 else value:.{decimals}f}".replace(".", ",")


def parse_decimal(text):
    """'8,5' -> Decimal('8.5'); vazio -> None; inválido -> ValueError."""
    text = (text or "").strip().replace(",", ".")
    if text == "":
        return None
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("número inválido") from exc
    if not value.is_finite():
        raise ValueError("número inválido")
    return value


def human_size(num_bytes):
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
