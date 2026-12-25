"""Tests de la garde de risque (aucun LLM)."""
import app.tools  # noqa: F401
from app.agents.risk_gate import assign_risks, fail_plan, risk_gate_node
from app.schemas import Plan, Risk, Step
from app.tools.base import REGISTRY


def _plan(*steps):
    return Plan(summary="s", steps=list(steps))


def _state(plan, error=None):
    return {"request_id": "absent", "plan": plan, "error": error}


def test_risque_du_registre_applique_et_risque_du_llm_ecrase():
    plan = assign_risks(_plan(Step(id=1, tool="tasks.list", args={}, risk="eleve"),
                              Step(id=2, tool="crm.delete", args={}, risk="faible"),
                              Step(id=3, tool="tasks.create", args={"title": "t"})))
    assert [step.risk for step in plan.steps] == [Risk.LOW, Risk.HIGH, Risk.MEDIUM]


def test_email_vers_domaine_externe_risque_eleve():
    plan = assign_risks(_plan(
        Step(id=1, tool="email.draft", args={"to": "a@exemple.com", "subject": "s", "body": "b"}),
        Step(id=2, tool="email.draft", args={"to": "a@ailleurs.org", "subject": "s", "body": "b"})))
    assert [step.risk for step in plan.steps] == [Risk.MEDIUM, Risk.HIGH]


def test_plus_de_cinq_modifications_risque_eleve(monkeypatch):
    """La règle de masse reste vérifiée seule : ici, l'outil est supposé de risque moyen."""
    from app.agents import risk_gate
    monkeypatch.setattr(risk_gate, "effective_risk", lambda tool, args: (
        Risk.MEDIUM if tool == "tasks.update" else REGISTRY[tool].risk))

    def updates(count):
        return [Step(id=i, tool="tasks.update", args={"task_id": i, "fields": {"status": "termine"}})
                for i in range(1, count + 1)]

    assert {s.risk for s in assign_risks(_plan(*updates(5))).steps} == {Risk.MEDIUM}
    masse = assign_risks(_plan(*updates(6), Step(id=7, tool="tasks.list", args={})))
    assert [s.risk for s in masse.steps] == [Risk.HIGH] * 6 + [Risk.LOW]


def test_noeud_liste_les_etapes_a_approuver(db):
    update = _plan(Step(id=1, tool="tasks.list", args={}),
                   Step(id=2, tool="email.send", args={"draft_id": 1}))
    result = risk_gate_node(_state(update))
    assert result["pending_approvals"] == [2] and result["error"] is None


def test_outil_absent_du_registre_fait_echouer_le_plan(db):
    result = risk_gate_node(_state(_plan(Step(id=1, tool="tasks.list", args={}),
                                         Step(id=2, tool="shell.run", args={}))))
    assert "shell.run" in result["error"] and result["pending_approvals"] == []
    assert [step.status for step in result["plan"].steps] == ["failed", "failed"]


def test_erreur_de_planification_fait_echouer_le_plan(db):
    result = risk_gate_node(_state(_plan(Step(id=1, tool="tasks.list", args={})), error="invalide"))
    assert result["plan"].steps[0].result == {"error": "invalide"}


def test_fail_plan_preserve_les_etapes_terminees():
    plan = fail_plan(_plan(Step(id=1, tool="tasks.list", args={}, status="done"),
                           Step(id=2, tool="tasks.list", args={})), "raison")
    assert [step.status for step in plan.steps] == ["done", "failed"]
