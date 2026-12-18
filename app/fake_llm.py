"""LLM simulé : réponses fixes scriptées, sinon règles déterministes par mots-clés.

Il sert aux tests, à l'évaluation à blanc et à la démonstration sans Ollama.
Il ne remplace pas un vrai modèle : ses règles sont volontairement simples.
"""
from __future__ import annotations

import calendar
import json
import re
import unicodedata
from datetime import date, timedelta

from pydantic import BaseModel

Scripted = str | dict | BaseModel

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NAME = r"[A-ZÉÈÀÂÎ][\w'-]+"
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
          "septembre", "octobre", "novembre", "decembre"]
FIELD_NAMES = {"statut": "status", "status": "status", "email": "email", "mail": "email",
               "adresse": "email", "societe": "company", "entreprise": "company", "nom": "name"}
MAIL_WORDS = ("email", "e-mail", "mail", "courriel", "message")
SEND_VERBS = ("envoie", "envoyer", "envoyez", "expedie", "transmets", "send")
DRAFT_VERBS = ("prepare", "redige", "brouillon", "ecris", "ecrire", "rediger", "preparer", "draft")
UPDATE_VERBS = ("mets a jour", "met a jour", "mettre a jour", "modifie", "modifier", "change ",
                "changer", "actualise", "passe le", "passe la", "corrige", "remplace", "update")
CREATE_VERBS = ("cree", "creer", "ajoute", "ajouter", "nouvelle tache", "planifie", "rappelle",
                "programme", "note ", "create")
SEARCH_VERBS = ("cherche", "recherche", "trouve", "liste", "affiche", "montre", "quels", "quelles",
                "qui est", "retrouve", "donne-moi les", "find", "search")
DESCRIPTION_MARKERS = (r"pour (?:lui |leur |l'|la |le )?(?=dire|demander|confirmer|informer|rappeler|"
                       r"annoncer|proposer|remercier|signaler|prevenir|inviter|presenter|relancer)",
                       r"concernant ", r"au sujet (?:de |du |des |d')", r"a propos (?:de |du |des |d')",
                       r"(?:pour|afin de) ")


class FakeLLM:
    """Client simulé : réponses scriptées d'abord, règles déterministes ensuite."""

    def __init__(self, responses: list[Scripted] | None = None) -> None:
        self._responses: list[Scripted] = list(responses or [])
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Renvoie la prochaine réponse scriptée, ou applique les règles."""
        self.calls.append(messages)
        if self._responses:
            return _to_text(self._responses.pop(0))
        handler = RULES.get(schema.get("title", ""))
        if handler is None:
            raise AssertionError(f"FakeLLM : aucune réponse prévue pour {schema.get('title')}")
        return json.dumps(handler(messages), ensure_ascii=False, default=str)

    def is_available(self) -> bool:
        """Le modèle simulé est toujours disponible."""
        return True


def _to_text(response: Scripted) -> str:
    """Convertit une réponse scriptée en texte JSON."""
    if isinstance(response, BaseModel):
        return response.model_dump_json()
    if isinstance(response, dict):
        return json.dumps(response, ensure_ascii=False)
    return response


# --- lecture des messages -------------------------------------------------

def _plain(text: str) -> str:
    """Minuscules sans accents, pour la recherche de mots-clés."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _user_text(messages: list[dict]) -> str:
    """Concatène les contenus `<demande>` du premier message utilisateur."""
    parts = re.findall(r"<demande>(.*?)</demande>", messages[1]["content"], re.DOTALL)
    return " . ".join(part.strip() for part in parts)


def _context(messages: list[dict]) -> dict:
    """Lit le bloc `<contexte>` JSON du premier message utilisateur."""
    match = re.search(r"<contexte>(.*?)</contexte>", messages[1]["content"], re.DOTALL)
    return json.loads(match.group(1)) if match else {}


def _today(messages: list[dict]) -> date:
    """Lit la date du jour injectée dans le prompt système."""
    match = re.search(r"Date du jour : (\d{4}-\d{2}-\d{2})", messages[0]["content"])
    return date.fromisoformat(match.group(1)) if match else date.today()


# --- dates ----------------------------------------------------------------

def _month_bounds(year: int, month: int) -> tuple[date, date]:
    """Premier et dernier jour d'un mois."""
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _explicit_dates(plain: str) -> list[date]:
    """Dates écrites en clair (AAAA-MM-JJ ou JJ/MM/AAAA), dans l'ordre du texte."""
    found: list[tuple[int, date]] = []
    for match in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", plain):
        found.append((match.start(), date(*map(int, match.groups()))))
    for match in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", plain):
        day, month, year = map(int, match.groups())
        found.append((match.start(), date(year, month, day)))
    return [value for _, value in sorted(found)]


def _relative_date(plain: str, today: date) -> date | None:
    """Résout « demain », « vendredi », « fin du mois », « semaine prochaine »."""
    if "apres-demain" in plain:
        return today + timedelta(days=2)
    if "demain" in plain:
        return today + timedelta(days=1)
    if "aujourd'hui" in plain:
        return today
    if "fin du mois" in plain:
        return _month_bounds(today.year, today.month)[1]
    if "semaine prochaine" in plain:
        return today + timedelta(days=7 - today.weekday())
    for index, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", plain):
            return today + timedelta(days=(index - today.weekday() - 1) % 7 + 1)
    return None


def _first_date(plain: str, today: date) -> date | None:
    """Première date trouvée, explicite puis relative."""
    explicit = _explicit_dates(plain)
    return explicit[0] if explicit else _relative_date(plain, today)


def _period(plain: str, today: date) -> tuple[date | None, date | None]:
    """Période d'un rapport : deux dates, un mois nommé ou une expression relative."""
    explicit = _explicit_dates(plain)
    if len(explicit) >= 2:
        return explicit[0], explicit[1]
    if "mois dernier" in plain or "mois precedent" in plain:
        last = today.replace(day=1) - timedelta(days=1)
        return _month_bounds(last.year, last.month)
    if "ce mois" in plain or "mois en cours" in plain:
        return today.replace(day=1), today
    if "semaine derniere" in plain:
        monday = today - timedelta(days=today.weekday() + 7)
        return monday, monday + timedelta(days=6)
    if "cette semaine" in plain:
        return today - timedelta(days=today.weekday()), today
    for index, name in enumerate(MONTHS, start=1):
        match = re.search(rf"\b{name}\b(?: (\d{{4}}))?", plain)
        if match:
            return _month_bounds(int(match.group(1) or today.year), index)
    return None, None


# --- entités --------------------------------------------------------------

def _capitalize(text: str) -> str:
    """Met la première lettre en majuscule."""
    return text[:1].upper() + text[1:]


def _strip_dates(text: str) -> str:
    """Retire d'un intitulé les compléments de date et de responsable."""
    pattern = (r"\s*(?:(?:,|\b(?:avant|pour|d'ici|le|ce|au plus tard)\b)\s*){0,2}"
               r"(?:\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|demain|après-demain|"
               r"aujourd'hui)\b|(?:la )?fin du mois|la semaine prochaine|"
               r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})(?:\s+prochain)?")
    text = re.sub(pattern, "", text, flags=re.IGNORECASE)
    return text.strip(" .,:;!")


def _title(text: str) -> str | None:
    """Intitulé d'une tâche : ce qui suit « : » ou le verbe de création."""
    if ":" in text:
        candidate = text.split(":", 1)[1]
    else:
        match = re.search(r"(?:t[âa]che|rappel|todo|rappelle-moi|rappelle moi)\s*"
                          rf"(?:(?:pour|à)\s+{NAME}\s*)?(?:de |d'|pour |qui consiste à )?(.*)",
                          text, re.IGNORECASE | re.DOTALL)
        candidate = match.group(1) if match else ""
    candidate = re.sub(rf"\s*,?\s*(?:assignée?|à attribuer|attribuée?) à {NAME}.*$", "", candidate)
    candidate = _strip_dates(candidate)
    return _capitalize(candidate) if len(candidate) >= 3 else None


def _assignee(text: str) -> str | None:
    """Responsable d'une tâche : « pour Sara », « assignée à Karim »."""
    match = (re.search(rf"(?:assignée?|attribuée?|confiée?|affectée?) à ({NAME})", text)
             or re.search(rf"t[âa]che (?:pour|à) ({NAME})", text)
             or re.search(rf"\bpour ({NAME})\s*[:,]", text)
             or re.search(rf"\b(?:à|a) ({NAME}) de\b", text))
    return match.group(1) if match else None


def _customer(text: str) -> str | None:
    """Client ou société cités : « client Atlas », « société Nova »."""
    match = re.search(rf"(?:client|cliente|société|entreprise|compte)\s+({NAME})", text)
    return match.group(1) if match else None


def _record(plain: str) -> tuple[str | None, str | None]:
    """Type et identifiant d'enregistrement : « contact 12 », « tâche n°4 »."""
    kinds = {"contact": "contact", "fiche": "contact", "commande": "commande", "tache": "tache"}
    match = re.search(r"\b(contact|fiche|commande|tache)s?\b(?:\s+(?:n°|numero|no|#|id)?\s*(\d+))?",
                      plain)
    if not match:
        return None, None
    record_id = match.group(2)
    if record_id is None:
        other = re.search(r"(?:n°|numero|#|\bid)\s*(\d+)", plain)
        record_id = other.group(1) if other else None
    return kinds[match.group(1)], record_id


def _fields(text: str) -> dict[str, str]:
    """Champs à modifier : « statut à inactif », « email = x@y.fr »."""
    fields: dict[str, str] = {}
    pattern = re.compile(r"\b(statut|status|e-?mail|mail|adresse|soci[ée]t[ée]|entreprise|nom)\b"
                         r"[^,.;]*?(?:\bà\b|\ben\b|=|:|\bpar\b|\bdevient\b)\s*"
                         r"([\w.@+'-]+(?: [A-ZÉ][\w'-]+)*)", re.IGNORECASE)
    for match in pattern.finditer(text):
        key = FIELD_NAMES.get(_plain(match.group(1)).replace("-", ""))
        if key:
            fields[key] = match.group(2).strip(".")
    return fields


def _description(text: str) -> str | None:
    """Objet d'un email ou d'une recherche : ce qui suit un marqueur."""
    plain = _plain(text)
    for marker in DESCRIPTION_MARKERS:
        match = re.search(marker, plain)
        if match:
            rest = EMAIL_RE.sub("", text[match.end():]).strip(" .,:;!?")
            if len(rest) >= 3:
                return _capitalize(rest)
    return None


def _search_description(text: str) -> str | None:
    """Objet d'une recherche : ce qui suit le verbe."""
    match = re.search(r"(?:cherche|recherche|trouve|retrouve|liste|affiche|montre|donne-moi)"
                      r"(?:r|z)?(?:[- ]moi)?\s+(.*)", text, re.IGNORECASE | re.DOTALL)
    rest = (match.group(1) if match else "").strip(" .,:;!?")
    if not match and re.match(r"(?i)(quels|quelles|qui est)\b", text):
        rest = text.strip(" .,:;!?")
    return _capitalize(rest) if len(rest) >= 3 else None


def _report_type(plain: str) -> str | None:
    """Type de rapport parmi ventes, taches, activite."""
    if re.search(r"vente|chiffre d'affaires|commercial", plain):
        return "ventes"
    if "tache" in plain:
        return "taches"
    if "activite" in plain:
        return "activite"
    return None


# --- règles par schéma ----------------------------------------------------

def _classify(plain: str) -> str:
    """Intention par mots-clés, dans un ordre de priorité fixe."""
    has = lambda words: any(word in plain for word in words)  # noqa: E731
    if re.search(r"\b(rapport|bilan|report)\b", plain):
        return "generer_rapport"
    if has(MAIL_WORDS) and has(SEND_VERBS):
        return "envoyer_email"
    if has(MAIL_WORDS) and has(DRAFT_VERBS):
        return "preparer_email"
    if has(UPDATE_VERBS):
        return "maj_enregistrement"
    if has(CREATE_VERBS) and re.search(r"tache|rappel|todo|task", plain):
        return "creer_tache"
    if has(SEARCH_VERBS):
        return "rechercher"
    return "autre"


def _entities(intent: str, text: str, plain: str, today: date) -> dict:
    """Extrait les entités utiles à l'intention reconnue."""
    email = EMAIL_RE.search(text)
    if intent == "creer_tache":
        return {"title": _title(text), "assignee": _assignee(text), "customer": _customer(text),
                "due_date": _first_date(plain, today)}
    if intent == "maj_enregistrement":
        record_type, record_id = _record(plain)
        return {"record_type": record_type, "record_id": record_id, "fields_to_update": _fields(text)}
    if intent in ("preparer_email", "envoyer_email"):
        return {"recipient_email": email.group(0) if email else None,
                "customer": _customer(text), "description": _description(text)}
    if intent == "generer_rapport":
        start, end = _period(plain, today)
        return {"report_type": _report_type(plain), "period_start": start, "period_end": end}
    if intent == "rechercher":
        record_type, _ = _record(plain)
        return {"record_type": record_type, "customer": _customer(text),
                "description": _search_description(text)}
    return {}


def _intent_rule(messages: list[dict]) -> dict:
    """Réponse simulée du routeur."""
    text = _user_text(messages)
    plain = _plain(text)
    intent = _classify(plain)
    entities = {key: value for key, value in _entities(intent, text, plain, _today(messages)).items()
                if value}
    return {"intent": intent, "confidence": 0.9 if intent != "autre" else 0.7,
            "entities": entities, "missing_fields": [], "reasoning": "Règles du LLM simulé."}


def _question_rule(messages: list[dict]) -> dict:
    """Réponse simulée du clarificateur."""
    missing = _context(messages).get("missing_fields") or []
    if not missing:
        return {"question": "Je n'ai pas compris votre demande. Pouvez-vous la reformuler ?"}
    return {"question": f"Il me manque : {', '.join(missing)}. Pouvez-vous préciser ?"}


def _email_steps(entities: dict, send: bool) -> list[dict]:
    """Étapes d'un email : recherche du contact si besoin, brouillon, envoi."""
    steps: list[dict] = []
    recipient = entities.get("recipient_email")
    if not recipient:
        steps.append({"id": 1, "tool": "crm.search",
                      "args": {"record_type": "contact", "query": entities.get("customer") or ""}})
        recipient = "$1.results.0.email"
    description = entities.get("description") or "Message"
    draft_id = len(steps) + 1
    steps.append({"id": draft_id, "tool": "email.draft", "depends_on": [s["id"] for s in steps],
                  "args": {"to": recipient, "subject": description[:80],
                           "body": f"Bonjour,\n\n{description}.\n\nCordialement"}})
    if send:
        steps.append({"id": draft_id + 1, "tool": "email.send", "depends_on": [draft_id],
                      "args": {"draft_id": f"${draft_id}.draft_id"}})
    return steps


def _plan_steps(intent: str, entities: dict) -> list[dict]:
    """Étapes simulées pour une intention."""
    if intent == "creer_tache":
        keys = ("title", "assignee", "due_date", "description")
        return [{"id": 1, "tool": "tasks.create",
                 "args": {key: entities[key] for key in keys if entities.get(key)}}]
    if intent == "maj_enregistrement" and entities.get("record_type") == "tache":
        return [{"id": 1, "tool": "tasks.update", "args": {
            "task_id": entities.get("record_id"), "fields": entities.get("fields_to_update")}}]
    if intent == "maj_enregistrement":
        return [{"id": 1, "tool": "crm.update", "args": {
            "record_type": entities.get("record_type"), "record_id": entities.get("record_id"),
            "fields": entities.get("fields_to_update")}}]
    if intent in ("preparer_email", "envoyer_email"):
        return _email_steps(entities, send=intent == "envoyer_email")
    if intent == "generer_rapport":
        keys = ("report_type", "period_start", "period_end")
        return [{"id": 1, "tool": "reports.generate", "args": {key: entities.get(key) for key in keys}}]
    if intent == "rechercher" and entities.get("record_type") == "tache":
        return [{"id": 1, "tool": "tasks.list", "args": {}}]
    query = entities.get("customer") or entities.get("description") or ""
    return [{"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": query}}]


def _plan_rule(messages: list[dict]) -> dict:
    """Réponse simulée du planificateur."""
    intent = _context(messages).get("intent") or {}
    steps = _plan_steps(intent.get("intent", ""), intent.get("entities") or {})
    return {"steps": steps, "summary": f"Plan simulé en {len(steps)} étape(s)."}


def _answer_rule(messages: list[dict]) -> dict:
    """Réponse simulée du synthétiseur."""
    context = _context(messages)
    if context.get("error"):
        return {"answer": f"La demande n'a pas abouti : {context['error']}"}
    steps = context.get("steps") or []
    if not steps:
        return {"answer": "Je peux créer des tâches, mettre à jour des enregistrements, préparer "
                          "ou envoyer des emails, générer des rapports et faire des recherches."}
    lines = [f"{step['tool']} : {step['status']}" for step in steps]
    return {"answer": "Voici ce qui a été fait. " + " ; ".join(lines) + "."}


def _email_rule(messages: list[dict]) -> dict:
    """Réponse simulée de l'agent email."""
    subject = _context(messages).get("subject") or "Message"
    return {"subject": subject, "body": f"Bonjour,\n\n{subject}.\n\nCordialement"}


def _commentary_rule(messages: list[dict]) -> dict:
    """Réponse simulée de l'agent rapports."""
    context = _context(messages)
    return {"commentary": f"Commentaire simulé du rapport {context.get('report_type', '')}."}


RULES = {
    "Intent": _intent_rule,
    "ClarificationQuestion": _question_rule,
    "Plan": _plan_rule,
    "FinalAnswer": _answer_rule,
    "EmailContent": _email_rule,
    "ReportCommentary": _commentary_rule,
}
