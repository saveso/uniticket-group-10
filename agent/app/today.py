"""La data di oggi, come la leggono gli agenti: da solo il modello non sa che giorno è."""

from datetime import datetime
from zoneinfo import ZoneInfo

# Il container è in UTC: con la sua ora, subito dopo mezzanotte in Italia sarebbe ancora ieri.
ROME = ZoneInfo("Europe/Rome")
DAYS = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")


def today(now: datetime | None = None) -> str:
    """Il giorno in Italia, per esempio «venerdì 25/12/2026». `now` serve ai test."""
    now = (now or datetime.now(ROME)).astimezone(ROME)
    return f"{DAYS[now.weekday()]} {now:%d/%m/%Y}"
