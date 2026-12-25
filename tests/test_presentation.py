"""Présentation de l'interface pendant la démonstration."""
import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"


def test_bouton_deploy_et_menu_streamlit_masques():
    assert tomllib.loads(CONFIG.read_text(encoding="utf-8"))["client"]["toolbarMode"] == "minimal"


def test_adresse_par_defaut_de_l_api_en_ipv4(monkeypatch):
    """« localhost » coûte environ deux secondes par appel sous Windows (essai IPv6 d'abord)."""
    import httpx
    from streamlit.testing.v1 import AppTest

    def refuse(method, url, **kwargs):
        raise httpx.ConnectError("refusé")

    monkeypatch.delenv("API_URL", raising=False)
    monkeypatch.setattr(httpx, "request", refuse)
    at = AppTest.from_file(str(CONFIG.parent.parent / "ui" / "streamlit_app.py"), default_timeout=30).run()
    at.sidebar.radio[0].set_value("Validations").run()
    assert at.error[0].value.startswith("API injoignable (http://127.0.0.1:8000)")
