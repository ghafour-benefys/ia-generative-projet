"""Champs à compléter que le modèle laisse dans un email (« [Votre Nom] », « [date] »).

Seul un crochet dont le contenu ressemble à un champ est reconnu : « [URGENT] » ou « [1] » n'en sont pas.
"""
from __future__ import annotations

import re

SIGNATURE_FIELD = (r"\[(?:(?:votre|vos|your)\b[^\]\n]*|(?:nom|prénom)(?: et)?(?: (?:nom|prénom))?|signature|"
                   r"poste|fonction|name)\]")
FIELD = re.compile(
    rf"{SIGNATURE_FIELD}|\[(?:(?:nom|prénom|name|insérer|insert|compléter|à compléter)\b[^\]\n]*|"
    r"(?:date|heure|lieu|adresse|téléphone|numéro|montant|entreprise|société)"
    r"(?: (?:du|de|des|à)\b[^\]\n]*)?)\]", re.IGNORECASE)
# Fin du texte faite seulement de champs de signature : sur leurs propres lignes, ou après « Cordialement, ».
SIGNATURE = re.compile(rf"(?:(?<=[^:\s])[ \t]*\n|(?<=cordialement), ?)\s*(?:{SIGNATURE_FIELD}\s*)+\Z",
                       re.IGNORECASE)


def find_placeholders(text: str) -> list[str]:
    """Champs à compléter présents dans le texte, dans l'ordre."""
    return FIELD.findall(text)


def strip_signature(text: str) -> str:
    """Texte sans la signature vide qui le termine ; le reste n'est jamais modifié."""
    match = SIGNATURE.search(text)
    return text[:match.start()].rstrip(" ,") if match else text
