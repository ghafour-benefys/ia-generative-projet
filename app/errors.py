"""Erreurs des outils, communes aux outils et aux connecteurs."""
from __future__ import annotations

from typing import Callable

from sqlalchemy.orm import Session


class ToolError(Exception):
    """Erreur générique d'exécution d'outil.

    `after_failure` écrit en base ce qui doit survivre à l'annulation de l'étape en échec.
    """

    after_failure: Callable[[Session], None] | None = None


class UnknownToolError(ToolError):
    """L'outil demandé n'est pas dans le registre."""


class ToolArgsError(ToolError):
    """Les arguments ne respectent pas le schéma de l'outil."""


class ApprovalRequiredError(ToolError):
    """Outil à risque élevé appelé sans approbation valide."""


class ToolExecutionError(ToolError):
    """L'outil a échoué pendant son exécution."""


class UncertainOutcomeError(ToolExecutionError):
    """Un service externe n'a pas confirmé une action : elle a peut-être eu lieu."""
