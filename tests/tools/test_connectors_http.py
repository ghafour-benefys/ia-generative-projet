"""Connecteurs Trello et HubSpot : mêmes résultats que la base simulée, aucune action sans approbation."""
from __future__ import annotations

import logging

import httpx
import pytest
from sqlalchemy import func, select

import app.tools  # noqa: F401
from app.agents.grounding import email_is_grounded, record_id_is_grounded
from app.api.approvals import describe
from app.db.models import AuditLog, Contact, Task
from app.tools.base import (ApprovalRequiredError, ToolExecutionError, UncertainOutcomeError, execute)
from app.tools.crm import read_contacts
from app.tools.reports import ReportArgs, _rows
from tests.tools.helpers import approve, make_request
from tests.tools.service_helpers import (HUBSPOT_ENV, SECRETS, TRELLO_ENV, WRITES, FakeHubSpot, FakeTrello,
                                         use)

HIGH_RISK = [("tasks.update", {"task_id": 7, "fields": {"title": "Neuf"}}),
             ("tasks.delete", {"task_id": 7}),
             ("crm.update", {"record_type": "contact", "record_id": 501, "fields": {"company": "Nova"}}),
             ("crm.delete", {"record_type": "contact", "record_id": 501})]


@pytest.fixture
def trello(monkeypatch):
    service = FakeTrello()
    use(monkeypatch, TRELLO_ENV, service)
    return service


@pytest.fixture
def hubspot(monkeypatch):
    service = FakeHubSpot()
    use(monkeypatch, HUBSPOT_ENV, service)
    return service


def service_of(tool, trello, hubspot):
    return trello if tool.startswith("tasks.") else hubspot


def run_approved(db, tool, args):
    """Exécute un appel approuvé."""
    make_request(db)
    approve(db, "req-1", 1, tool, args)
    return execute(tool, args, db, request_id="req-1", step_id=1)


# --- Approbation -------------------------------------------------------------------------------

@pytest.mark.parametrize("tool, args", HIGH_RISK)
def test_sans_approbation_aucun_appel_au_service(db, trello, hubspot, tool, args):
    make_request(db)
    with pytest.raises(ApprovalRequiredError):
        execute(tool, args, db, request_id="req-1", step_id=1)
    assert trello.requests == [] and hubspot.requests == []


@pytest.mark.parametrize("tool, args", HIGH_RISK)
def test_arguments_changes_apres_approbation_aucun_appel(db, trello, hubspot, tool, args):
    make_request(db)
    approve(db, "req-1", 1, tool, {**args, "ajout": "x"})
    with pytest.raises(ApprovalRequiredError, match="ont changé"):
        execute(tool, args, db, request_id="req-1", step_id=1)
    assert trello.requests == [] and hubspot.requests == []


# --- Pannes ------------------------------------------------------------------------------------

@pytest.mark.parametrize("code", [401, 403])
@pytest.mark.parametrize("tool, args", HIGH_RISK)
def test_acces_refuse_clair_et_sans_secret(db, trello, hubspot, tool, args, code):
    service = service_of(tool, trello, hubspot)
    service.failure = code
    with pytest.raises(ToolExecutionError, match="accès refusé") as error:
        run_approved(db, tool, args)
    logged = str([row.payload for row in db.scalars(select(AuditLog))])
    assert not any(secret in str(error.value) + logged for secret in SECRETS)
    assert service.count(*WRITES) == 0


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("lent"), httpx.RemoteProtocolError("coupé"), 502])
@pytest.mark.parametrize("tool, args", HIGH_RISK)
def test_ecriture_sans_reponse_resultat_inconnu_et_un_seul_essai(db, trello, hubspot, tool, args, failure):
    service = service_of(tool, trello, hubspot)
    service.failure, service.fails_on = failure, WRITES
    with pytest.raises(UncertainOutcomeError, match="résultat inconnu"):
        run_approved(db, tool, args)
    assert service.count(*WRITES) == 1


@pytest.mark.parametrize("failure, message", [
    (httpx.ConnectError("x"), "rien n'a été fait"), (httpx.ConnectTimeout("x"), "rien n'a été fait"),
    (httpx.ReadTimeout("x"), "ne répond pas"), (429, "429"), (400, "demande refusée")])
def test_lecture_en_echec(db, trello, failure, message):
    trello.failure = failure
    with pytest.raises(ToolExecutionError, match=message) as error:
        execute("tasks.list", {}, db)
    assert not isinstance(error.value, UncertainOutcomeError)
    assert len(trello.requests) == 1


def test_creation_sans_reponse_un_seul_essai(db, trello):
    trello.failure, trello.fails_on = httpx.ReadTimeout("lent"), ("POST",)
    with pytest.raises(UncertainOutcomeError):
        execute("tasks.create", {"title": "T"}, db)
    assert trello.count("POST") == 1


def test_connecteur_incomplet_ne_retombe_pas_sur_la_base_simulee(db, trello, monkeypatch):
    monkeypatch.setenv("TRELLO_TOKEN", "")
    with pytest.raises(ToolExecutionError, match="TRELLO_TOKEN"):
        execute("tasks.create", {"title": "T"}, db)
    assert trello.requests == [] and db.scalar(select(func.count(Task.id))) == 0


def test_secrets_dans_l_en_tete_jamais_dans_l_adresse_ni_les_journaux(db, trello, hubspot, caplog):
    caplog.set_level(logging.DEBUG)
    execute("tasks.list", {}, db)
    execute("crm.get", {"record_type": "contact", "record_id": 501}, db)
    sent = trello.requests + hubspot.requests
    assert all(request.headers["Authorization"] for request in sent)
    assert not any(secret in str(request.url) + caplog.text for secret in SECRETS for request in sent)


# --- Trello ------------------------------------------------------------------------------------

def test_trello_liste_meme_forme_que_la_base_simulee(db, trello):
    result = execute("tasks.list", {"assignee": "sara", "status": "a_faire"}, db)
    assert result == {"count": 1, "tasks": [
        {"task_id": 7, "title": "Relancer Atlas", "description": None, "assignee": "Sara Benali",
         "status": "a_faire", "due_date": "2026-12-31"}]}


def test_trello_liste_hors_configuration_garde_son_nom(db, trello):
    assert [t["status"] for t in execute("tasks.list", {}, db)["tasks"]] == ["Idées", "a_faire"]


def test_trello_creation(db, trello):
    result = execute("tasks.create", {"title": "Appeler", "assignee": "Sara", "due_date": "2026-12-30"}, db)
    assert result == {"task_id": 8, "title": "Appeler", "description": None, "assignee": "Sara Benali",
                      "status": "a_faire", "due_date": "2026-12-30"}
    assert db.scalar(select(func.count(Task.id))) == 0


@pytest.mark.parametrize("name, reason", [("Karim", "plusieurs membres"), ("Paul", "aucun membre")])
def test_trello_responsable_ambigu_ou_inconnu_refuse_avant_ecriture(db, trello, name, reason):
    with pytest.raises(ToolExecutionError, match=reason):
        execute("tasks.create", {"title": "T", "assignee": name}, db)
    assert trello.count("POST") == 0


def test_trello_modification_avant_apres(db, trello):
    fields = {"status": "termine", "due_date": "2027-01-05", "assignee": "Karim Haddad"}
    result = run_approved(db, "tasks.update", {"task_id": 7, "fields": fields})
    assert result["task_id"] == 7
    assert (result["before"]["status"], result["before"]["assignee"]) == ("a_faire", "Sara Benali")
    assert {name: result["after"][name] for name in fields} == fields


def test_trello_statut_inconnu_refuse_avant_ecriture(db, trello):
    with pytest.raises(ToolExecutionError, match="statut inconnu"):
        run_approved(db, "tasks.update", {"task_id": 7, "fields": {"status": "perdu"}})
    assert trello.count("PUT") == 0


def test_trello_suppression(db, trello):
    result = run_approved(db, "tasks.delete", {"task_id": 7})
    assert result["deleted"]["title"] == "Relancer Atlas" and len(trello.cards) == 1


def test_trello_tache_introuvable(db, trello):
    with pytest.raises(ToolExecutionError, match="Tâche 99 introuvable"):
        run_approved(db, "tasks.delete", {"task_id": 99})
    assert trello.count("DELETE") == 0


# --- HubSpot -----------------------------------------------------------------------------------

def test_hubspot_recherche_et_lecture_meme_forme(db, hubspot):
    contact = {"record_id": 501, "name": "Claire Dupont", "email": "claire@atlas.fr", "company": "Atlas",
               "status": "actif"}
    assert execute("crm.search", {"record_type": "contact", "query": "Claire"}, db) == {
        "count": 1, "results": [contact]}
    assert execute("crm.get", {"record_type": "contact", "record_id": 501}, db) == contact


def test_hubspot_modification_avant_apres(db, hubspot):
    args = {"record_type": "contact", "record_id": 501,
            "fields": {"status": "inactif", "name": "Claire Le Goff"}}
    result = run_approved(db, "crm.update", args)
    assert (result["before"]["status"], result["after"]["status"]) == ("actif", "inactif")
    assert (result["after"]["name"], result["after"]["company"]) == ("Claire Le Goff", "Atlas")
    assert hubspot.contacts["501"]["lastname"] == "Le Goff"


def test_hubspot_suppression(db, hubspot):
    args = {"record_type": "contact", "record_id": 501}
    assert run_approved(db, "crm.delete", args)["deleted"]["name"] == "Claire Dupont"
    assert hubspot.contacts == {}


def test_hubspot_contact_absent(db, hubspot):
    with pytest.raises(ToolExecutionError, match="introuvable"):
        execute("crm.get", {"record_type": "contact", "record_id": 3}, db)


# --- Reste de l'application --------------------------------------------------------------------

def test_controles_des_entites_lisent_le_crm_actif(db, hubspot):
    local = db.scalars(select(Contact)).first()
    assert email_is_grounded("claire@atlas.fr", "écris à Claire", db)
    assert not email_is_grounded(local.email, "écris à quelqu'un", db)
    assert record_id_is_grounded("501", "le contact Claire Dupont", db)


def test_trop_de_contacts_aucun_nom_resolu(db, hubspot):
    hubspot.endless = True
    assert read_contacts(db) == []


def test_rapport_compte_les_donnees_du_service(db, trello, hubspot):
    period = {"period_start": "2024-01-01", "period_end": "2026-12-31"}
    rows = dict(_rows(ReportArgs(report_type="taches", **period), db))
    assert rows["Tâches créées"] == 2 and rows["Tâches à faire"] == 1
    assert dict(_rows(ReportArgs(report_type="ventes", **period), db))["Contacts actifs (à ce jour)"] == 1


def test_file_de_validation_montre_les_valeurs_du_service_sans_le_rappeler(db, hubspot):
    make_request(db)
    row = approve(db, "req-1", 1, "crm.update", HIGH_RISK[2][1], status="pending")
    assert describe(db, row)["changes"] == [{"field": "société", "before": "Atlas", "after": "Nova"}]
    describe(db, row)
    assert len(hubspot.requests) == 1


def test_file_de_validation_survit_a_un_service_en_panne(db, hubspot):
    hubspot.failure = httpx.ReadTimeout("lent")
    make_request(db)
    rows = [approve(db, "req-1", step, "crm.delete", {"record_type": "contact", "record_id": record},
                    status="pending") for step, record in ((1, 501), (2, 502))]
    actions = [describe(db, row)["action"] for row in rows]
    assert all("valeurs actuelles illisibles" in action for action in actions)
    assert len(hubspot.requests) == 1


def test_validation_deja_decidee_sans_appel_au_service(db, hubspot):
    make_request(db)
    describe(db, approve(db, "req-1", 1, *HIGH_RISK[3]))
    assert hubspot.requests == []
