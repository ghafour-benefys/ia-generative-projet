"""Dates relatives calculées par le code, jamais par le modèle.

Le routeur recopie l'expression de l'utilisateur (« avant vendredi », « le mois dernier ») dans
`date_text` ; ce module la convertit à partir de la date du jour. Fonctions pures.

Règles : un nom de jour désigne sa prochaine occurrence, aujourd'hui exclu ; « avant X » donne X ;
une expression qui n'est pas reconnue en entier n'est pas résolue, et l'application pose la question.
"""
from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date, timedelta
from typing import Callable

from app.schemas import Entities, Intent, IntentType, compute_missing_fields

Period = tuple[date, date]
UNSPECIFIED = "non précisée"
WEEKDAYS = {name: index % 7 for index, name in enumerate(
    ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche",
     "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"])}
MONTHS = {name: index % 12 + 1 for index, name in enumerate(
    ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
     "octobre", "novembre", "decembre", "january", "february", "march", "april", "may", "june",
     "july", "august", "september", "october", "november", "december"])}
NUMBERS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
           "huit": 8, "neuf": 9, "dix": 10}
DAY = "|".join(WEEKDAYS)
MONTH = "|".join(MONTHS)
FILLERS = frozenset(
    "avant d ici pour au plus tard le la les l ce cette a de du des prochain prochaine courant "
    "jusqu jusque des que vers matin soir midi sur en cours mois periode annee an semaine pendant "
    "depuis tout toute by before on next the this until for of during in".split())
DEADLINE_WORDS = re.compile(r"(?:avant|d'ici|pour|au plus tard|jusqu'a|by|before|until)(?: l[ea]| the)? $")


def normalize(text: str) -> str:
    """Minuscules, sans accents ni ponctuation, espaces simples."""
    decomposed = unicodedata.normalize("NFD", text.lower().replace("’", "'"))
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^\w/' -]", " ", plain).split())


def month_bounds(year: int, month: int) -> Period:
    """Premier et dernier jour d'un mois."""
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _shift_month(day: date, months: int) -> date:
    """Premier jour du mois situé `months` mois plus tard (ou plus tôt)."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _safe_date(year: int, month: int, day: int) -> date | None:
    """Date si elle existe au calendrier, sinon `None`."""
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _upcoming(month: int, day: int, year: str | None, today: date) -> date | None:
    """Jour et mois donnés : l'année écrite, sinon la prochaine occurrence à partir d'aujourd'hui."""
    if year:
        return _safe_date(int(year), month, day)
    candidate = _safe_date(today.year, month, day)
    if candidate is not None and candidate >= today:
        return candidate
    return _safe_date(today.year + 1, month, day)


def _next_weekday(name: str, today: date, extra_days: int = 0) -> date:
    """Prochaine occurrence du jour nommé, aujourd'hui exclu."""
    return today + timedelta(days=(WEEKDAYS[name] - today.weekday() - 1) % 7 + 1 + extra_days)


def _friday(today: date, weeks: int = 0) -> date:
    """Vendredi de la semaine en cours (ou suivante) ; le prochain si la semaine est finie."""
    if weeks:
        return today + timedelta(days=4 - today.weekday() + 7 * weeks)
    return today + timedelta(days=(4 - today.weekday()) % 7)


def _in_delay(count: str, unit: str, today: date) -> date:
    """« dans N jours / semaines / mois »."""
    number = int(count) if count.isdigit() else NUMBERS[count]
    if unit.startswith(("jour", "day")):
        return today + timedelta(days=number)
    if unit.startswith(("semaine", "week")):
        return today + timedelta(weeks=number)
    target = _shift_month(today, number)
    return target.replace(day=min(today.day, calendar.monthrange(target.year, target.month)[1]))


def _day_of_month(day: int, today: date) -> date | None:
    """« le 15 » : ce mois-ci si le jour n'est pas passé, sinon le mois suivant."""
    this_month = _safe_date(today.year, today.month, day)
    if this_month is not None and this_month >= today:
        return this_month
    following = _shift_month(today, 1)
    return _safe_date(following.year, following.month, day)


DueRule = tuple[str, Callable[[re.Match, date], "date | None"], bool]
DUE_RULES: list[DueRule] = [
    (r"(\d{4})-(\d{2})-(\d{2})", lambda m, t: _safe_date(int(m[1]), int(m[2]), int(m[3])), True),
    (r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", lambda m, t: _upcoming(int(m[2]), int(m[1]), m[3], t), True),
    (rf"(\d{{1,2}})(?:er)? ({MONTH})(?: (\d{{4}}))?",
     lambda m, t: _upcoming(MONTHS[m[2]], int(m[1]), m[3], t), True),
    (r"apres[- ]demain|day after tomorrow", lambda m, t: t + timedelta(days=2), True),
    (r"demain|tomorrow", lambda m, t: t + timedelta(days=1), True),
    (r"aujourd'?hui|today", lambda m, t: t, True),
    (r"fin (?:du |de )mois prochain", lambda m, t: _shift_month(t, 2) - timedelta(days=1), True),
    (r"fin (?:du |de |de ce )?mois|end of (?:the |this )?month",
     lambda m, t: month_bounds(t.year, t.month)[1], True),
    (r"fin (?:de |de la )?semaine prochaine|end of next week", lambda m, t: _friday(t, 1), True),
    (r"fin (?:de |de la |de cette )?semaine|end of (?:the |this )?week", lambda m, t: _friday(t), True),
    (r"fin (?:de l'|d')annee|end of (?:the |this )?year", lambda m, t: date(t.year, 12, 31), True),
    (rf"({DAY}) en (huit|quinze)",
     lambda m, t: _next_weekday(m[1], t, 7 if m[2] == "huit" else 14), True),
    (rf"({DAY})", lambda m, t: _next_weekday(m[1], t), True),
    (r"semaine prochaine|next week", lambda m, t: _friday(t, 1), True),
    (rf"(?:dans|in) (\d+|{'|'.join(NUMBERS)}) (jours?|semaines?|mois|days?|weeks?|months?)",
     lambda m, t: _in_delay(m[1], m[2], t), True),
    (r"le (\d{1,2})(?:er)?", lambda m, t: _day_of_month(int(m[1]), t), False),
]


def _quarter(today: date, shift: int) -> Period:
    """Bornes du trimestre courant (`shift` = 0) ou précédent (-1)."""
    start = _shift_month(date(today.year, 3 * ((today.month - 1) // 3) + 1, 1), 3 * shift)
    return start, _shift_month(start, 3) - timedelta(days=1)


def _range(match: re.Match, today: date) -> Period | None:
    """« du 1er au 15 février [2026] », « du 28 janvier au 3 février »."""
    day1, month1, year1, day2, month2, year2 = match.groups()
    year = int(year2) if year2 else _named_month(month2, None, today)[0].year
    end = _safe_date(year, MONTHS[month2], int(day2))
    start = _safe_date(int(year1) if year1 else year, MONTHS[month1 or month2], int(day1))
    if start and end and start > end and not year1:
        start = _safe_date(year - 1, MONTHS[month1 or month2], int(day1))
    return (start, end) if start and end and start <= end else None


def _named_month(name: str, year: str | None, today: date) -> Period:
    """Mois nommé : l'année écrite, sinon le plus récent qui n'est pas dans le futur."""
    month = MONTHS[name]
    if year:
        return month_bounds(int(year), month)
    return month_bounds(today.year if month <= today.month else today.year - 1, month)


def _last_month(today: date) -> Period:
    """Bornes du mois précédent."""
    previous = _shift_month(today, -1)
    return month_bounds(previous.year, previous.month)


def _last_week(today: date) -> Period:
    """Du lundi au dimanche de la semaine précédente."""
    monday = today - timedelta(days=today.weekday() + 7)
    return monday, monday + timedelta(days=6)


PeriodRule = tuple[str, Callable[[re.Match, date], "Period | None"], bool]
PERIOD_RULES: list[PeriodRule] = [
    (rf"du (\d{{1,2}})(?:er)? (?:({MONTH}) )?(?:(\d{{4}}) )?au (\d{{1,2}})(?:er)? ({MONTH})(?: (\d{{4}}))?",
     _range, True),
    (r"mois (?:dernier|precedent|passe)|last month",
     lambda m, t: _last_month(t), True),
    (r"ce mois(?:-ci)?|mois (?:en cours|courant)|this month", lambda m, t: (t.replace(day=1), t), True),
    (r"semaine (?:derniere|passee|precedente)|last week", lambda m, t: _last_week(t), True),
    (r"cette semaine|semaine en cours|this week",
     lambda m, t: (t - timedelta(days=t.weekday()), t), True),
    (r"annee (?:derniere|passee|precedente)|an dernier|last year",
     lambda m, t: (date(t.year - 1, 1, 1), date(t.year - 1, 12, 31)), True),
    (r"cette annee|annee en cours|this year", lambda m, t: (date(t.year, 1, 1), t), True),
    (r"(?:dernier trimestre|trimestre (?:dernier|precedent))|last quarter",
     lambda m, t: _quarter(t, -1), True),
    (r"ce trimestre|trimestre en cours|this quarter", lambda m, t: (_quarter(t, 0)[0], t), True),
    (r"hier|yesterday", lambda m, t: (t - timedelta(days=1), t - timedelta(days=1)), True),
    (r"aujourd'?hui|today", lambda m, t: (t, t), True),
    (rf"(?<!\d )(?<!\der )({MONTH})(?: (\d{{4}}))?", lambda m, t: _named_month(m[1], m[2], t), True),
    (r"(20\d{2})", lambda m, t: (date(int(m[1]), 1, 1), date(int(m[1]), 12, 31)), False),
]


def _matches(text: str, rules: list, today: date, scanning: bool) -> list[tuple[int, str, object]]:
    """Expressions reconnues dans le texte normalisé : (position, texte, valeur), sans recouvrement."""
    found: list[tuple[int, str, object]] = []
    masked = text
    for pattern, resolver, scannable in rules:
        if scanning and not scannable:
            continue
        for match in re.finditer(rf"(?<![\w/-])(?:{pattern})(?![\w/-])", masked):
            value = resolver(match, today)
            if value is not None:
                found.append((match.start(), match.group(0), value))
                masked = masked[:match.start()] + "#" * len(match.group(0)) + masked[match.end():]
    return sorted(found)


def _resolve(expression: str, rules: list, today: date) -> object | None:
    """Valeur de l'expression si elle est reconnue en entier (mots de liaison mis à part)."""
    text = normalize(expression)
    found = _matches(text, rules, today, scanning=False)
    if len(found) != 1:
        return None
    position, matched, value = found[0]
    rest = text[:position] + " " + text[position + len(matched):]
    leftover = [word for word in re.split(r"[ ']", rest) if word and word not in FILLERS]
    return None if leftover else value


def resolve_due(expression: str, today: date) -> date | None:
    """Date d'échéance désignée par l'expression, ou `None` si elle n'est pas reconnue."""
    return _resolve(expression, DUE_RULES, today)


def resolve_period(expression: str, today: date) -> Period | None:
    """Période (début, fin) désignée par l'expression, ou `None` si elle n'est pas reconnue."""
    text = normalize(expression)
    explicit = [value for _, _, value in _matches(text, DUE_RULES[:2], today, scanning=False)]
    if len(explicit) == 2 and explicit[0] <= explicit[1]:
        return explicit[0], explicit[1]
    return _resolve(expression, PERIOD_RULES, today)


def due_expressions(text: str, today: date) -> list[tuple[str, date]]:
    """Expressions de date trouvées dans un texte libre, dans l'ordre : (expression, date)."""
    return [(matched, value) for _, matched, value in
            _matches(normalize(text), DUE_RULES, today, scanning=True)]


def period_expressions(text: str, today: date) -> list[tuple[str, Period]]:
    """Expressions de période trouvées dans un texte libre : (expression, (début, fin))."""
    return [(matched, value) for _, matched, value in
            _matches(normalize(text), PERIOD_RULES, today, scanning=True)]


def scan_due(text: str, today: date) -> date | None:
    """Échéance lue dans la demande : la seule date citée, sinon la seule introduite par « avant »."""
    normalized = normalize(text)
    found = _matches(normalized, DUE_RULES, today, scanning=True)
    if len({value for _, _, value in found}) == 1:
        return found[0][2]
    deadlines = {value for position, _, value in found
                 if DEADLINE_WORDS.search(normalized[:position])}
    return deadlines.pop() if len(deadlines) == 1 else None


def scan_period(text: str, today: date) -> Period | None:
    """Période lue dans la demande, si une seule y est citée."""
    values = {value for _, value in period_expressions(text, today)}
    return values.pop() if len(values) == 1 else None


def _has_digit(text: str) -> bool:
    """Vrai si l'utilisateur a écrit au moins un chiffre (une date explicite en contient)."""
    return any(ch.isdigit() for ch in text)


def _task_dates(entities: Entities, text: str, today: date) -> dict:
    """Échéance d'une tâche : expression résolue par le code, sinon date explicite du modèle."""
    expression = entities.date_text
    due = resolve_due(expression, today) if expression else None
    due = due or (scan_due(text, today) if expression or entities.due_date else None)
    if due is None and not expression and entities.due_date:
        if _has_digit(text):
            return {}
        expression = UNSPECIFIED
    return {"due_date": due, "date_text": expression}


def _report_dates(entities: Entities, text: str, today: date) -> dict:
    """Période d'un rapport : expression résolue par le code, sinon dates explicites du modèle."""
    expression = entities.date_text
    period = resolve_period(expression, today) if expression else None
    period = period or scan_period(text, today)
    if period is None and not expression and entities.period_start and entities.period_end \
            and _has_digit(text):
        return {}
    start, end = period or (None, None)
    return {"period_start": start, "period_end": end}


def apply_dates(intent: Intent, text: str, today: date) -> Intent:
    """Remplace les dates du modèle par celles calculées depuis ce que l'utilisateur a écrit.

    `text` est tout ce que l'utilisateur a écrit. Une date fournie par le modèle sans expression
    n'est gardée que si la demande contient une date explicite (au moins un chiffre).
    """
    if intent.intent is IntentType.CREATE_TASK:
        updates = _task_dates(intent.entities, text, today)
    elif intent.intent is IntentType.GENERATE_REPORT:
        updates = _report_dates(intent.entities, text, today)
    else:
        return intent
    entities = intent.entities.model_copy(update=updates)
    return intent.model_copy(update={"entities": entities, "missing_fields":
                                     compute_missing_fields(intent.intent, entities)})
