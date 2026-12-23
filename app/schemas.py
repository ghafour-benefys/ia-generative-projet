"""Contrats de données entre le LLM, les agents et les outils."""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import BaseModel, Field


class IntentType(str, Enum):
    """Liste fermée des intentions reconnues."""

    CREATE_TASK = "creer_tache"
    UPDATE_RECORD = "maj_enregistrement"
    PREPARE_EMAIL = "preparer_email"
    SEND_EMAIL = "envoyer_email"
    GENERATE_REPORT = "generer_rapport"
    SEARCH = "rechercher"
    OTHER = "autre"


class Entities(BaseModel):
    """Informations extraites de la demande.

    L'ordre des champs compte : la sortie contrainte du modèle les écrit dans cet ordre,
    et un champ ne peut plus être produit une fois qu'un champ suivant a été écrit.
    `date_text` reçoit l'expression de date telle que l'utilisateur l'a écrite (« avant
    vendredi », « le mois dernier ») : c'est le code qui la convertit (`app/dates.py`).
    """

    title: str | None = None
    assignee: str | None = None
    date_text: str | None = None
    due_date: date | None = None
    customer: str | None = None
    recipient_email: str | None = None
    record_type: str | None = None
    record_id: str | None = None
    fields_to_update: dict[str, str] = Field(default_factory=dict)
    report_type: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    description: str | None = None


class Intent(BaseModel):
    """Intention détectée par le routeur."""

    intent: IntentType
    confidence: float = Field(ge=0, le=1)
    entities: Entities
    missing_fields: list[str] = Field(default_factory=list)
    reasoning: str = Field(default="", max_length=300)


class Risk(str, Enum):
    """Niveau de risque d'un outil ou d'une étape."""

    LOW = "faible"
    MEDIUM = "moyen"
    HIGH = "eleve"


# Borne écrite dans le schéma de sortie transmis au modèle (`maxItems`) : aucune intention n'admet
# un plan plus long (voir `MAX_STEPS` dans `app/agents/plan_policy.py`). Sans elle, un petit modèle
# peut énumérer des étapes jusqu'au plafond de jetons. Le contrôle du plan reçu reste celui de
# `plan_policy` : la borne contraint la génération, elle ne remplace pas les règles du code.
MAX_PLAN_STEPS = 6


class Step(BaseModel):
    """Étape d'un plan : un appel d'outil."""

    id: int
    tool: str
    args: dict
    depends_on: list[int] = Field(default_factory=list,
                                  json_schema_extra={"maxItems": MAX_PLAN_STEPS - 1})
    risk: Risk | None = None
    status: str = "pending"
    result: dict | None = None


class Plan(BaseModel):
    """Plan d'actions ordonné."""

    steps: list[Step] = Field(json_schema_extra={"maxItems": MAX_PLAN_STEPS})
    summary: str


class ApprovalDecision(BaseModel):
    """Décision humaine sur une étape sensible."""

    step_id: int
    decision: str
    edited_args: dict | None = None
    comment: str | None = None


REQUIRED_FIELDS: dict[IntentType, list[tuple[str, ...]]] = {
    IntentType.CREATE_TASK: [("title",)],
    IntentType.UPDATE_RECORD: [("record_type",), ("record_id",), ("fields_to_update",)],
    IntentType.PREPARE_EMAIL: [("recipient_email",), ("description",)],
    IntentType.SEND_EMAIL: [("recipient_email",), ("description",)],
    IntentType.GENERATE_REPORT: [("report_type",), ("period_start",), ("period_end",)],
    IntentType.SEARCH: [("description", "customer", "assignee", "record_type")],
    IntentType.OTHER: [],
}


def compute_missing_fields(intent: IntentType, entities: Entities) -> list[str]:
    """Renvoie les champs obligatoires absents pour cette intention.

    Chaque groupe est une alternative : un seul champ renseigné suffit.
    Le premier nom du groupe sert à désigner le manque. Une échéance exprimée par
    l'utilisateur mais non convertie en date compte comme un manque.
    """
    missing: list[str] = []
    for group in REQUIRED_FIELDS[intent]:
        if not any(getattr(entities, name) for name in group):
            missing.append(group[0])
    if intent is IntentType.CREATE_TASK and entities.date_text and not entities.due_date:
        missing.append("due_date")
    return missing


class ClarificationQuestion(BaseModel):
    """Question unique posée par le clarificateur."""

    question: str = Field(min_length=1, max_length=300)


class FinalAnswer(BaseModel):
    """Résumé final rédigé par le synthétiseur."""

    answer: str = Field(min_length=1, max_length=1500)


class EmailContent(BaseModel):
    """Objet et corps d'un email rédigés par l'agent email."""

    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class ReportCommentary(BaseModel):
    """Commentaire rédigé par l'agent rapports."""

    commentary: str = Field(min_length=1, max_length=1500)
