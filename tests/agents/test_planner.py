"""Tests du planificateur."""
import pytest

import app.tools  # noqa: F401
from app import llm
from app.agents.planner import catalogue, make_plan, sanitize_plan, validate_plan
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, Plan, Step


def _intent(**entities):
    return Intent(intent="envoyer_email", confidence=0.9, entities=Entities(**entities), reasoning="t")


def test_catalogue_noms_et_descriptions_sans_risque():
    text = catalogue()
    assert "- tasks.create :" in text and "- email.send :" in text and "eleve" not in text


def test_plan_fixe_du_llm_et_prompt_balise():
    fake = FakeLLM([{"summary": "s", "steps": [{"id": 1, "tool": "tasks.list", "args": {}}]}])
    llm.set_llm(fake)
    plan = make_plan(_intent(), "Liste les tâches", [])
    assert plan.steps[0].tool == "tasks.list"
    system, user = fake.calls[0][0]["content"], fake.calls[0][1]["content"]
    assert "- crm.search :" in system and "<demande>Liste les tâches</demande>" in user


def test_plan_simule_email_en_deux_etapes():
    plan = make_plan(_intent(recipient_email="a@exemple.com", description="Confirmer"), "x", [])
    assert [step.tool for step in plan.steps] == ["email.draft", "email.send"]
    assert plan.steps[1].args == {"draft_id": "$1.draft_id"} and plan.steps[1].depends_on == [1]
    assert validate_plan(plan) is None


def test_champs_reserves_au_code_ecrases():
    plan = Plan(summary="s", steps=[Step(id=1, tool="email.draft", args={}, risk="faible",
                                         status="done", result={"x": 1}),
                                    Step(id=2, tool="email.send", args={"draft_id": "$1.draft_id"})])
    clean = sanitize_plan(plan)
    assert (clean.steps[0].risk, clean.steps[0].status, clean.steps[0].result) == (None, "pending", None)
    assert clean.steps[1].depends_on == [1]


def test_validation_du_plan():
    def plan(*steps):
        return Plan(summary="s", steps=list(steps))

    assert "aucune étape" in validate_plan(plan())
    assert "outil inconnu" in validate_plan(plan(Step(id=1, tool="x.y", args={})))
    assert "en double" in validate_plan(plan(Step(id=1, tool="tasks.list", args={}),
                                             Step(id=1, tool="tasks.list", args={})))
    assert "dépend" in validate_plan(plan(Step(id=1, tool="tasks.list", args={}, depends_on=[2])))
    assert "arguments invalides" in validate_plan(plan(Step(id=1, tool="tasks.create", args={})))
    assert "arguments invalides" in validate_plan(plan(
        Step(id=1, tool="tasks.list", args={}),
        Step(id=2, tool="email.send", args={"draft_id": "$1.draft_id", "x": 1}, depends_on=[1]),
        Step(id=3, tool="email.draft", args={"to": "pas-une-adresse"}, depends_on=[1])))


def test_references_et_contenu_d_email_completes_plus_tard_toleres():
    """Une référence `$n.champ` et un brouillon sans objet ni corps restent valides :
    la référence est résolue à l'exécution, le contenu est rédigé par l'agent email."""
    plan = Plan(summary="s", steps=[
        Step(id=1, tool="crm.search", args={"query": "Atlas"}),
        Step(id=2, tool="email.draft", args={"to": "$1.results.0.email"}, depends_on=[1]),
        Step(id=3, tool="email.send", args={"draft_id": "$2.draft_id"}, depends_on=[2])])
    assert validate_plan(plan) is None


def _intent_dates(intent, **entities):
    from app.schemas import Entities, Intent
    return Intent(intent=intent, confidence=0.9, entities=Entities(**entities))


def _plan_dates(tool, **args):
    from app.schemas import Plan, Step
    return Plan(steps=[Step(id=1, tool=tool, args=args)], summary="")


def test_periode_du_rapport_imposee_par_l_intention():
    """Le planificateur recopie parfois une autre semaine : la période calculée par le code prime."""
    from app.agents.planner import impose_dates
    intent = _intent_dates("generer_rapport", report_type="activite",
                           period_start="2026-12-21", period_end="2026-12-23")
    plan = _plan_dates("reports.generate", report_type="activite",
                       period_start="2026-12-14", period_end="2026-12-20")
    fixed, corrections = impose_dates(plan, intent)
    assert fixed.steps[0].args == {"report_type": "activite", "period_start": "2026-12-21",
                                   "period_end": "2026-12-23"}
    assert corrections == ({"step_id": 1, "arg": "period_start", "from": "2026-12-14", "to": "2026-12-21"},
                           {"step_id": 1, "arg": "period_end", "from": "2026-12-20", "to": "2026-12-23"})


def test_echeance_inventee_par_le_planificateur_retiree():
    from app.agents.planner import impose_dates
    intent = _intent_dates("creer_tache", title="Relancer Atlas")
    fixed, corrections = impose_dates(_plan_dates("tasks.create", title="Relancer Atlas",
                                                  due_date="2026-12-31"), intent)
    assert fixed.steps[0].args == {"title": "Relancer Atlas"}
    assert corrections == ({"step_id": 1, "arg": "due_date", "from": "2026-12-31", "to": None},)


def test_dates_conformes_ou_autre_outil_inchanges():
    from app.agents.planner import impose_dates
    intent = _intent_dates("creer_tache", title="Relancer Atlas", due_date="2026-12-25")
    plan = _plan_dates("tasks.create", title="Relancer Atlas", due_date="2026-12-25")
    assert impose_dates(plan, intent) == (plan, ())
    autre = _plan_dates("tasks.update", task_id=7, fields={"due_date": "2027-01-10"})
    assert impose_dates(autre, _intent_dates("maj_enregistrement", record_id="7")) == (autre, ())


def test_graphe_periode_corrigee_et_journalisee():
    from app import llm
    from app.db.models import Report
    from app.db.session import session_scope
    from app.fake_llm import FakeLLM
    from sqlalchemy import select
    from tests.graph_helpers import events, request_row, submit
    llm.set_llm(FakeLLM([
        {"intent": "generer_rapport", "confidence": 0.9, "entities": {
            "report_type": "activite", "period_start": "2026-11-01", "period_end": "2026-11-30"}},
        {"summary": "Rapport", "steps": [{"id": 1, "tool": "reports.generate", "args": {
            "report_type": "activite", "period_start": "2026-10-01", "period_end": "2026-10-31"}}]}]))
    request_id = submit("Fais-moi le rapport d'activité du 01/11/2026 au 30/11/2026")
    assert request_row(request_id).status == "done"
    with session_scope() as db:
        report = db.scalars(select(Report)).one()
        assert (report.period_start.isoformat(), report.period_end.isoformat()) == (
            "2026-11-01", "2026-11-30")
    assert events(request_id).count(("planner", "plan_date_corrected")) == 2


@pytest.mark.parametrize("intent_name, entities, borne", [
    ("generer_rapport", {"report_type": "ventes", "period_start": "2026-11-01",
                         "period_end": "2026-11-30"}, 1),
    ("rechercher", {"assignee": "Sara"}, 2),
    ("envoyer_email", {"recipient_email": "sara.benali@exemple.com", "description": "Bonjour"}, 3),
    ("maj_enregistrement", {"record_type": "contact", "record_id": "3",
                            "fields_to_update": {"status": "inactif"}}, 6),
])
def test_schema_du_plan_borne_au_plafond_de_l_intention(intent_name, entities, borne):
    """Le modèle reçoit un schéma qui ne lui laisse pas écrire plus d'étapes que l'intention n'en admet."""
    from app import llm
    from app.agents.planner import make_plan

    seen = []

    class Temoin:
        def chat(self, messages, schema):
            seen.append(schema)
            return '{"steps": [], "summary": "vide"}'

        def is_available(self):
            return True

    llm.set_llm(Temoin())
    plan = make_plan(_intent_dates(intent_name, **entities), "demande", [])
    assert seen[0]["title"] == "Plan" and seen[0]["properties"]["steps"]["maxItems"] == borne
    assert type(plan) is Plan and plan.steps == []
