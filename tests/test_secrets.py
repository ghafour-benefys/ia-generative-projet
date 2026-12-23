"""Aucun secret dans le dépôt : `.env` ignoré et jamais suivi, `.env.example` factice."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SENSITIVE = re.compile(r"TOKEN|PASSWORD|SECRET|KEY")
DUMMY = "change-me"


def _example_values() -> dict[str, str]:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line.strip() and not line.startswith("#")]
    return {name.strip(): value.strip() for name, value in pairs}


def _git(*args: str) -> str:
    try:
        done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("dépôt git indisponible dans cet environnement")
    return done.stdout.strip()


def test_env_est_ignore_par_git():
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()


def test_env_example_ne_contient_que_des_valeurs_factices():
    sensitive = {name: value for name, value in _example_values().items() if SENSITIVE.search(name)}
    assert {"DB_PASSWORD", "WEBHOOK_TOKEN", "USER_TOKENS", "VALIDATOR_TOKEN"} <= sensitive.keys()
    for name, value in sensitive.items():
        secrets = [entry.split(":")[-1] for entry in value.split(",") if entry]
        assert all(secret.startswith(DUMMY) for secret in secrets), name


def test_env_n_est_suivi_dans_aucun_commit():
    assert _git("ls-files", ".env") == ""
    assert _git("log", "--all", "--oneline", "--", ".env") == ""
