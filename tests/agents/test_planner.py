"""Tests du planificateur."""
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
