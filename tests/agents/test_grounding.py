"""Tests du rejet des valeurs inventées par le LLM (adresse, identifiant, client)."""
from sqlalchemy import select

from app import llm
from app.agents.grounding import ground_intent, plan_grounding_error, user_text
from app.db.models import AuditLog, EmailDraft
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, Plan, Step
from tests.graph_helpers import approvals, events, request_row, submit


def _intent(intent, **entities):
    return Intent(intent=intent, confidence=0.9, entities=Entities(**entities), reasoning="test")


def _rejected(db):
    rows = db.scalars(select(AuditLog).where(AuditLog.event == "invented_value_rejected")).all()
    return [(row.payload["field"], row.payload["value"]) for row in rows]


def test_adresse_inventee_effacee_et_signalee_manquante(db):
    intent = _intent("envoyer_email", recipient_email="client@nova.com", description="Retard")
    result = ground_intent(intent, "Envoie un mail au client Nova pour le retard", db, "r1")
    assert result.entities.recipient_email is None
    assert result.missing_fields == ["recipient_email"]
    assert _rejected(db) == [("recipient_email", "client@nova.com")]


def test_adresse_ecrite_par_l_utilisateur_conservee(db):
    intent = _intent("envoyer_email", recipient_email="Paul@Ailleurs.org", description="Devis")
    result = ground_intent(intent, "Écris à paul@ailleurs.org pour le devis", db)
    assert result.entities.recipient_email == "Paul@Ailleurs.org" and result.missing_fields == []
    assert _rejected(db) == []


def test_adresse_d_un_contact_de_la_base_conservee(db):
    intent = _intent("envoyer_email", recipient_email="karim.haddad@exemple.com", description="x")
    result = ground_intent(intent, "Envoie un mail à Karim pour confirmer", db)
    assert result.entities.recipient_email == "karim.haddad@exemple.com"


def test_identifiant_invente_efface(db):
    intent = _intent("maj_enregistrement", record_type="contact", record_id="42",
                     fields_to_update={"status": "inactif"})
    result = ground_intent(intent, "Passe le contact de chez Zeta à inactif", db, "r1")
    assert result.entities.record_id is None and result.missing_fields == ["record_id"]
    assert _rejected(db) == [("record_id", "42")]


def test_identifiant_ecrit_ou_contact_nomme_conserve(db):
    update = {"record_type": "contact", "fields_to_update": {"status": "inactif"}}
    written = ground_intent(_intent("maj_enregistrement", record_id="3", **update),
                            "Passe le statut du contact 3 à inactif", db)
    named = ground_intent(_intent("maj_enregistrement", record_id="2", **update),
                          "Passe Karim Haddad à inactif", db)
    part_of_number = ground_intent(_intent("maj_enregistrement", record_id="3", **update),
                                   "Passe le contact 13 à inactif", db)
    assert written.entities.record_id == "3" and named.entities.record_id == "2"
    assert part_of_number.entities.record_id is None


def test_client_invente_efface_client_reel_conserve(db):
    invented = ground_intent(_intent("creer_tache", title="Relancer", customer="Zenith"),
                             "Crée une tâche : relancer le client", db, "r1")
    written = ground_intent(_intent("creer_tache", title="Relancer", customer="société Nova"),
                            "Relance la Société Nova demain", db)
    in_base = ground_intent(_intent("creer_tache", title="Relancer", customer="atlas"),
                            "Relance le client de Claire", db)
    assert invented.entities.customer is None and invented.missing_fields == []
    assert written.entities.customer == "société Nova" and in_base.entities.customer == "atlas"
    assert _rejected(db) == [("customer", "Zenith")]


def test_reponse_de_clarification_compte_comme_texte_utilisateur(db):
    history = [{"role": "assistant", "content": "À quelle adresse ?"},
               {"role": "user", "content": "à nouveau@partenaire.org"}]
    intent = _intent("envoyer_email", recipient_email="nouveau@partenaire.org", description="x")
    result = ground_intent(intent, user_text("Envoie le devis", history), db)
    assert result.entities.recipient_email == "nouveau@partenaire.org"


def test_plan_avec_valeurs_inventees_refuse(db):
    plan = Plan(summary="s", steps=[
        Step(id=1, tool="crm.search", args={"record_type": "contact", "query": "Zenith"}),
        Step(id=2, tool="email.draft", args={"to": "contact@zenith.com", "subject": "s", "body": "b"}),
        Step(id=3, tool="crm.update", args={"record_type": "contact", "record_id": 42,
                                            "fields": {"status": "inactif"}})])
    error = plan_grounding_error(plan, "Préviens le client du retard", db, "r1")
    assert "Zenith" in error and "contact@zenith.com" in error and "42" in error
    assert [field for field, _ in _rejected(db)] == ["query", "to", "record_id"]


def test_plan_fonde_accepte_y_compris_les_references(db):
    plan = Plan(summary="s", steps=[
        Step(id=1, tool="crm.search", args={"record_type": "contact", "query": "Nova"}),
        Step(id=2, tool="email.draft", args={"to": "$1.results.0.email", "subject": "s", "body": "b"}),
        Step(id=3, tool="crm.update", args={"record_type": "contact", "record_id": 3,
                                            "fields": {"status": "inactif"}}),
        Step(id=4, tool="tasks.list", args={})])
    assert plan_grounding_error(plan, "Écris au client Nova et passe le contact 3 à inactif", db) is None
    assert _rejected(db) == []


def test_graphe_adresse_inventee_par_le_routeur_part_en_clarification():
    llm.set_llm(FakeLLM([{"intent": "envoyer_email", "confidence": 0.9, "reasoning": "t",
                          "entities": {"recipient_email": "client@zenith.com",
                                       "description": "Annoncer le retard"}}]))
    request_id = submit("Envoie un mail au client pour annoncer le retard")
    assert request_row(request_id).status == "clarifying"
    assert ("router", "invented_value_rejected") in events(request_id)
    assert not any(event == "tool_called" for _, event in events(request_id))


def test_graphe_adresse_inventee_par_le_planificateur_bloque_l_execution():
    intent = {"intent": "preparer_email", "confidence": 0.9, "reasoning": "t",
              "entities": {"customer": "Nova", "description": "Annoncer le retard"}}
    plan = {"summary": "s", "steps": [{"id": 1, "tool": "email.draft", "args": {
        "to": "client@nova.com", "subject": "Retard", "body": "Bonjour"}}]}
    llm.set_llm(FakeLLM([intent, plan, plan]))
    request_id = submit("Prépare un mail pour le client Nova pour annoncer le retard")
    assert request_row(request_id).status == "failed"
    assert events(request_id).count(("planner", "invented_value_rejected")) == 2
    assert not any(event == "tool_called" for _, event in events(request_id))
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).all() == []


def test_graphe_adresse_valide_suit_son_cours_normal():
    request_id = submit("Envoie un email à claire.dupont@atlas-industries.fr pour confirmer la visite")
    assert request_row(request_id).status == "awaiting_approval"
    assert "email.send" in [approval.tool for approval in approvals(request_id)]
    assert ("router", "invented_value_rejected") not in events(request_id)
