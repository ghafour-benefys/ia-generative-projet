"""Données de démonstration : contacts, tâches et emails déjà envoyés.

Usage : `python scripts/seed_demo.py`

Écrit dans la base désignée par `DATABASE_URL` (par défaut `sqlite:///./data/agent.db`, la base
de l'API hors Docker ; avec Docker : `docker compose exec api python scripts/seed_demo.py`).
Rejouable : une donnée déjà présente n'est pas ajoutée deux fois. Les cinq contacts de base
gardent leur numéro (le contact 3 reste Claire Dupont) et chaque client de démonstration reste
unique, pour que les scénarios de docs/DEMO.md se déroulent de la même façon avant et après.
Les dates sont relatives au jour du lancement : les rapports « mois dernier » ne sont jamais vides.
Aucun email n'est envoyé : les lignes « envoye » sont de simples enregistrements.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.models import Contact, EmailDraft, Task, utcnow  # noqa: E402
from app.db.session import init_db, session_scope  # noqa: E402

MARKER = "seed-demo"
CONTACTS = [
    ("Nadia El Amrani", "nadia.elamrani@sirius-logistique.example", "Sirius", "actif"),
    ("Thomas Girard", "thomas.girard@vega-assurances.example", "Vega", "prospect"),
    ("Hélène Martin", "helene.martin@lyra-sante.example", "Lyra", "actif"),
    ("Youssef Alaoui", "youssef.alaoui@exemple.com", "Interne", "actif"),
]
# (titre, responsable, créée il y a N jours, échéance dans N jours après la création, statut)
TASKS = [
    ("Préparer le devis de renouvellement Atlas", "Sara", 40, 7, "termine"),
    ("Relancer Nova pour la facture de novembre", "Karim", 35, 5, "termine"),
    ("Mettre à jour la fiche du client Orion", "Sara", 31, 3, "termine"),
    ("Organiser la revue trimestrielle des comptes", "Youssef", 28, 14, "termine"),
    ("Envoyer la proposition commerciale à Sirius", "Karim", 20, 10, "termine"),
    ("Planifier la démonstration produit pour Vega", "Sara", 12, 15, "a_faire"),
    ("Vérifier les conditions du contrat Lyra", "Youssef", 9, 12, "a_faire"),
    ("Préparer le bilan commercial de fin d'année", "Karim", 6, 20, "a_faire"),
    ("Rappeler Atlas au sujet de la formation", "Sara", 3, 10, "a_faire"),
    ("Mettre à jour le tableau de suivi des relances", "Youssef", 1, 7, "a_faire"),
]
# (destinataire, objet, corps, envoyé il y a N jours ; None = encore en brouillon)
EMAILS = [
    ("claire.dupont@atlas-industries.fr", "Devis de renouvellement",
     "Bonjour Claire,\n\nVous trouverez ci-joint notre devis pour le renouvellement du contrat.\n\nCordialement", 38),
    ("marc.lefevre@nova-conseil.fr", "Facture de novembre",
     "Bonjour Marc,\n\nSauf erreur de notre part, la facture de novembre reste à régler.\n\nCordialement", 33),
    ("karim.haddad@exemple.com", "Compte rendu de la revue trimestrielle",
     "Bonjour Karim,\n\nVoici le compte rendu de la revue trimestrielle des comptes.\n\nCordialement", 25),
    ("julie.moreau@orion-tech.fr", "Confirmation du rendez-vous",
     "Bonjour Julie,\n\nJe vous confirme notre rendez-vous de la semaine prochaine.\n\nCordialement", 8),
    ("sara.benali@exemple.com", "Points à préparer pour Vega",
     "Bonjour Sara,\n\nPeux-tu préparer les points à présenter lors de la démonstration ?\n\nMerci", None),
]


def _add_contacts(db: Session) -> int:
    """Ajoute les contacts absents (reconnus à leur adresse)."""
    known = set(db.scalars(select(Contact.email)))
    new = [Contact(name=name, email=email, company=company, status=status)
           for name, email, company, status in CONTACTS if email not in known]
    db.add_all(new)
    return len(new)


def _add_tasks(db: Session, now: datetime) -> int:
    """Ajoute les tâches absentes (reconnues à leur titre)."""
    known = set(db.scalars(select(Task.title).where(Task.request_id == MARKER)))
    new = [Task(title=title, assignee=assignee, status=status, request_id=MARKER,
                created_at=now - timedelta(days=age),
                due_date=(now - timedelta(days=age) + timedelta(days=delay)).date())
           for title, assignee, age, delay, status in TASKS if title not in known]
    db.add_all(new)
    return len(new)


def _add_emails(db: Session, now: datetime) -> int:
    """Ajoute les emails absents (reconnus à leur objet)."""
    known = set(db.scalars(select(EmailDraft.subject).where(EmailDraft.request_id == MARKER)))
    new = [EmailDraft(to_address=to, subject=subject, body=body, request_id=MARKER,
                      status="brouillon" if age is None else "envoye",
                      sent_at=None if age is None else now - timedelta(days=age))
           for to, subject, body, age in EMAILS if subject not in known]
    db.add_all(new)
    return len(new)


def seed() -> dict[str, int]:
    """Crée les tables si besoin, ajoute les données manquantes et renvoie ce qui a été ajouté."""
    init_db()
    now = utcnow()
    with session_scope() as db:
        return {"contacts": _add_contacts(db), "taches": _add_tasks(db, now),
                "emails": _add_emails(db, now)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name, count in seed().items():
        print(f"{name} ajoutés : {count}")
