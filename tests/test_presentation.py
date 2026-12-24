"""Présentation de l'interface pendant la démonstration."""
import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"


def test_bouton_deploy_et_menu_streamlit_masques():
    assert tomllib.loads(CONFIG.read_text(encoding="utf-8"))["client"]["toolbarMode"] == "minimal"
