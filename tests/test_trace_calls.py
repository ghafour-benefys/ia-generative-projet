"""Tests du script de trace des appels au modèle (sans modèle réel)."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from app.db.session import init_db

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "trace_calls.py"


def _module():
    spec = importlib.util.spec_from_file_location("trace_calls", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_rejeu_d_un_message_complet_va_jusqu_au_plan():
    init_db()
    outcome = _module().replay("Crée une tâche pour Sara : relancer le client Atlas avant le 15/01/2027")
    assert outcome["intent"] == "creer_tache" and outcome["tools"] == ["tasks.create"]
    assert outcome["plan_error"] is None


def test_rejeu_d_un_message_incomplet_s_arrete_au_routeur():
    init_db()
    outcome = _module().replay("Génère le rapport des ventes")
    assert outcome["tools"] is None and "period_start" in outcome["missing"]


def test_mesures_d_un_appel_et_signalement_du_delai():
    last = SimpleNamespace(prompt_eval_count=900, eval_count=800, load_duration=2_000_000_000,
                           prompt_eval_duration=1_500_000_000, eval_duration=130_000_000_000,
                           done_reason="length")
    measures = _module()._measures(last, 133.2, 120.0)
    assert (measures["prompt_tokens"], measures["output_tokens"]) == (900, 800)
    assert (measures["prompt_s"], measures["generation_s"]) == (1.5, 130.0)
    assert measures["done_reason"] == "length" and measures["over_app_timeout"]
    assert not _module()._measures(last, 40.0, 120.0)["over_app_timeout"]
