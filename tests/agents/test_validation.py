"""Tests de la validation des valeurs extraites par le routeur (format, valeurs vides, prénom)."""
import pytest
from sqlalchemy import select

from app import llm
from app.agents.router import check_intent
from app.agents.validation import is_placeholder, validate_intent
from app.db.models import AuditLog, Contact
from app.fake_llm import FakeLLM
from app.graph import get_state_values
from app.schemas import Entities, Intent
from tests.graph_helpers import events, request_row, submit


def _intent(intent, **entities):
    return Intent(intent=intent, confidence=0.9, entities=Entities(**entities))


def _rejected(db, event="invalid_value_rejected"):
    rows = db.scalars(select(AuditLog).where(AuditLog.event == event)).all()
    return [(row.payload["field"], row.payload["value"], row.payload["reason"]) for row in rows]


@pytest.mark.parametrize("value", ["null", "NULL", "None", "n/a", "N/A", "Unknown", "inconnu",
                                   "Inconnu ", "", "   "])
def test_valeurs_vides_reconnues(value):
    assert is_placeholder(value)


@pytest.mark.parametrize("value", ["Nullité du contrat", "Karim", "a@b.fr", "inconnue du service"])
def test_valeurs_reelles_non_confondues(value):
    assert not is_placeholder(value)


def test_texte_null_efface_et_champ_signale_manquant(db):
    intent = _intent("preparer_email", recipient_email="null", description="null")
    result = validate_intent(intent, db, "r1")
    assert result.entities.recipient_email is None and result.entities.description is None
    assert result.missing_fields == ["recipient_email", "description"]
    assert _rejected(db) == [("recipient_email", "null", "valeur vide"),
                             ("description", "null", "valeur vide")]


def test_valeur_vide_dans_un_champ_facultatif_effacee_sans_question(db):
    intent = _intent("creer_tache", title="Relancer Atlas", assignee="N/A", customer="Unknown")
    result = validate_intent(intent, db, "r1")
    assert result.entities.assignee is None and result.entities.customer is None
    assert result.missing_fields == []
    assert [field for field, _, _ in _rejected(db)] == ["assignee", "customer"]


def test_valeur_vide_dans_les_champs_a_modifier(db):
    intent = _intent("maj_enregistrement", record_type="contact", record_id="3",
                     fields_to_update={"status": "inconnu"})
    result = validate_intent(intent, db, "r1")
    assert result.entities.fields_to_update == {}
    assert result.missing_fields == ["fields_to_update"]
    assert _rejected(db) == [("fields_to_update.status", "inconnu", "valeur vide")]


def test_prenom_a_la_place_d_une_adresse_resolu_par_un_contact_unique(db):
    intent = _intent("envoyer_email", recipient_email="Karim", description="Confirmer la réunion")
    result = validate_intent(intent, db, "r1")
    assert result.entities.recipient_email == "karim.haddad@exemple.com"
    assert result.missing_fields == []
    row = db.scalars(select(AuditLog).where(AuditLog.event == "invalid_value_rejected")).one()
    assert row.payload == {"field": "recipient_email", "value": "Karim",
                           "reason": "format d'adresse invalide",
                           "resolved_to": "karim.haddad@exemple.com"}


def test_prenom_inconnu_efface_et_demande_a_l_utilisateur(db):
    intent = _intent("envoyer_email", recipient_email="Bertrand", description="Confirmer")
    result = validate_intent(intent, db, "r1")
    assert result.entities.recipient_email is None
    assert result.missing_fields == ["recipient_email"]
    assert _rejected(db) == [("recipient_email", "Bertrand", "format d'adresse invalide")]


def test_prenom_porte_par_plusieurs_contacts_demande_a_l_utilisateur(db):
    db.add(Contact(name="Karim Benali", email="karim.benali@exemple.com", company="Orion"))
    db.flush()
    intent = _intent("envoyer_email", recipient_email="karim", description="Confirmer")
    result = validate_intent(intent, db, "r1")
    assert result.entities.recipient_email is None
    assert result.missing_fields == ["recipient_email"]


def test_texte_quelconque_refuse_comme_adresse(db):
    for value in ("le client Atlas", "karim.haddad@", "@exemple.com", "karim haddad@exemple.com"):
        result = validate_intent(_intent("envoyer_email", recipient_email=value, description="x"), db)
        assert result.entities.recipient_email is None, value


def test_adresse_bien_formee_conservee_sans_rejet(db):
    intent = _intent("envoyer_email", recipient_email="Paul@Ailleurs.org", description="Devis")
    result = validate_intent(intent, db, "r1")
    assert result.entities.recipient_email == "Paul@Ailleurs.org" and result.missing_fields == []
    assert _rejected(db) == []


def test_adresse_inventee_bien_formee_rejetee_par_le_controle_suivant(db):
    """Le format est valide : c'est le contrôle des valeurs inventées qui l'efface."""
    intent = _intent("envoyer_email", recipient_email="client@zenith.com", description="Retard")
    result = check_intent(intent, "Envoie un mail au client pour annoncer le retard", db, "r1")
    assert result.entities.recipient_email is None
    assert result.missing_fields == ["recipient_email"]
    assert _rejected(db) == []
    assert db.scalars(select(AuditLog.event)).all() == ["invented_value_rejected"]


def test_prenom_resolu_accepte_ensuite_comme_adresse_de_contact(db):
    intent = _intent("envoyer_email", recipient_email="Karim", description="Confirmer")
    result = check_intent(intent, "Envoie un email à Karim pour confirmer", db, "r1")
    assert result.entities.recipient_email == "karim.haddad@exemple.com"
    assert db.scalars(select(AuditLog.event)).all() == ["invalid_value_rejected", "contact_resolved"]


def test_graphe_prenom_inconnu_part_en_clarification():
    llm.set_llm(FakeLLM([{"intent": "envoyer_email", "confidence": 0.9,
                          "entities": {"recipient_email": "Bertrand",
                                       "description": "Confirmer la réunion"}}]))
    request_id = submit("Envoie un email à Bertrand pour confirmer la réunion")
    assert request_row(request_id).status == "clarifying"
    assert ("router", "invalid_value_rejected") in events(request_id)
    assert not any(event == "tool_called" for _, event in events(request_id))


def test_graphe_texte_null_part_en_clarification():
    llm.set_llm(FakeLLM([{"intent": "preparer_email", "confidence": 0.9,
                          "entities": {"recipient_email": "null", "description": "null"}}]))
    request_id = submit("Prépare un email pour le client")
    assert request_row(request_id).status == "clarifying"
    assert events(request_id).count(("router", "invalid_value_rejected")) == 2


def test_graphe_prenom_d_un_contact_unique_poursuit_avec_son_adresse():
    llm.set_llm(FakeLLM([{"intent": "envoyer_email", "confidence": 0.9,
                          "entities": {"recipient_email": "Karim",
                                       "description": "Confirmer la réunion"}}]))
    request_id = submit("Envoie un email à Karim pour confirmer la réunion")
    row = request_row(request_id)
    assert row.status == "awaiting_approval"
    assert row.intent["entities"]["recipient_email"] == "karim.haddad@exemple.com"
    assert ("router", "invalid_value_rejected") in events(request_id)


@pytest.mark.parametrize("value", ["chiffre_affaires", "commercial", "mensuel", "ventes et tâches"])
def test_type_de_rapport_hors_liste_efface_et_signale_manquant(db, value):
    intent = _intent("generer_rapport", report_type=value, period_start="2026-11-01",
                     period_end="2026-11-30")
    result = validate_intent(intent, db, "r1")
    assert result.entities.report_type is None
    assert result.missing_fields == ["report_type"]
    assert _rejected(db) == [("report_type", value, "type de rapport hors liste")]


@pytest.mark.parametrize("value, kept", [("ventes", "ventes"), ("Tâches", "taches"),
                                         ("ACTIVITÉ", "activite"), (" taches ", "taches")])
def test_type_de_rapport_de_la_liste_garde_sous_sa_forme_exacte(db, value, kept):
    intent = _intent("generer_rapport", report_type=value, period_start="2026-11-01",
                     period_end="2026-11-30")
    result = validate_intent(intent, db, "r1")
    assert result.entities.report_type == kept and result.missing_fields == []
    assert _rejected(db) == []


def test_graphe_type_de_rapport_hors_liste_part_en_clarification():
    llm.set_llm(FakeLLM([{"intent": "generer_rapport", "confidence": 0.9, "entities": {
        "report_type": "chiffre_affaires", "period_start": "2026-11-01", "period_end": "2026-11-30"}}]))
    request_id = submit("Fais-moi un rapport du 01/11/2026 au 30/11/2026")
    assert request_row(request_id).status == "clarifying"
    assert get_state_values(request_id)["intent"].missing_fields == ["report_type"]
    assert ("router", "invalid_value_rejected") in events(request_id)
    assert not any(event == "tool_called" for _, event in events(request_id))
