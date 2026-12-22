"""Dates relatives : calcul par le code à partir d'une date du jour fixée."""
from datetime import date

import pytest

from app.dates import (UNSPECIFIED, apply_dates, resolve_due, resolve_period, scan_due,
                       scan_period)
from app.schemas import Entities, Intent, IntentType

MARDI = date(2026, 12, 22)


def _task(text, today=MARDI, **entities):
    intent = Intent(intent=IntentType.CREATE_TASK, confidence=0.9,
                    entities=Entities(title="Relancer Atlas", **entities))
    return apply_dates(intent, text, today)


def _report(text, today=MARDI, **entities):
    intent = Intent(intent=IntentType.GENERATE_REPORT, confidence=0.9,
                    entities=Entities(report_type="ventes", **entities))
    return apply_dates(intent, text, today)


# --- nom de jour : prochaine occurrence, aujourd'hui exclu ---

@pytest.mark.parametrize("today, attendu", [
    (date(2026, 12, 21), date(2026, 12, 25)),   # lundi
    (date(2026, 12, 22), date(2026, 12, 25)),   # mardi
    (date(2026, 12, 23), date(2026, 12, 25)),   # mercredi
    (date(2026, 12, 24), date(2026, 12, 25)),   # jeudi
    (date(2026, 12, 25), date(2027, 1, 1)),     # vendredi : pas aujourd'hui, le suivant
    (date(2026, 12, 26), date(2027, 1, 1)),     # samedi
    (date(2026, 12, 27), date(2027, 1, 1)),     # dimanche
])
def test_vendredi_depuis_chaque_jour_de_la_semaine(today, attendu):
    assert resolve_due("vendredi", today) == attendu


@pytest.mark.parametrize("jour, attendu", [
    ("lundi", date(2026, 12, 28)), ("mardi", date(2026, 12, 29)), ("mercredi", date(2026, 12, 23)),
    ("jeudi", date(2026, 12, 24)), ("vendredi", date(2026, 12, 25)), ("samedi", date(2026, 12, 26)),
    ("dimanche", date(2026, 12, 27)), ("Friday", date(2026, 12, 25)),
])
def test_chaque_nom_de_jour_depuis_un_mardi(jour, attendu):
    assert resolve_due(jour, MARDI) == attendu


@pytest.mark.parametrize("expression", [
    "avant vendredi", "d'ici vendredi", "pour vendredi", "Vendredi prochain", "au plus tard vendredi",
    "avant le vendredi", "by Friday",
])
def test_avant_x_donne_x_comme_echeance(expression):
    assert resolve_due(expression, MARDI) == date(2026, 12, 25)


# --- autres expressions ---

@pytest.mark.parametrize("expression, attendu", [
    ("demain", date(2026, 12, 23)), ("après-demain", date(2026, 12, 24)),
    ("aujourd'hui", date(2026, 12, 22)), ("dans 3 jours", date(2026, 12, 25)),
    ("dans deux semaines", date(2027, 1, 5)), ("vendredi en huit", date(2027, 1, 1)),
    ("la semaine prochaine", date(2027, 1, 1)), ("fin de semaine", date(2026, 12, 25)),
    ("le 28 décembre", date(2026, 12, 28)), ("15/01", date(2027, 1, 15)),
    ("2027-02-03", date(2027, 2, 3)), ("le 30", date(2026, 12, 30)), ("le 5", date(2027, 1, 5)),
])
def test_autres_expressions_d_echeance(expression, attendu):
    assert resolve_due(expression, MARDI) == attendu


@pytest.mark.parametrize("today, attendu", [
    (date(2026, 12, 22), date(2026, 12, 31)), (date(2026, 2, 10), date(2026, 2, 28)),
    (date(2028, 2, 10), date(2028, 2, 29)), (date(2026, 4, 30), date(2026, 4, 30)),
])
def test_fin_du_mois(today, attendu):
    assert resolve_due("avant la fin du mois", today) == attendu


def test_changement_d_annee():
    assert resolve_due("demain", date(2026, 12, 31)) == date(2027, 1, 1)
    assert resolve_due("lundi", date(2026, 12, 30)) == date(2027, 1, 4)
    assert resolve_due("fin de l'année", date(2026, 12, 30)) == date(2026, 12, 31)
    assert resolve_due("dans un mois", date(2026, 12, 31)) == date(2027, 1, 31)
    assert resolve_period("le mois dernier", date(2027, 1, 5)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert resolve_period("la semaine dernière", date(2027, 1, 1)) == (date(2026, 12, 21),
                                                                      date(2026, 12, 27))
    assert resolve_period("novembre", date(2027, 1, 5)) == (date(2026, 11, 1), date(2026, 11, 30))


@pytest.mark.parametrize("expression", [
    "bientôt", "dès que possible", "à la Saint-Sylvestre", "vendredi ou lundi", "le 31 février",
    "avant les vacances", "", "le mois prochain",
])
def test_expression_non_resoluble(expression):
    assert resolve_due(expression, MARDI) is None


@pytest.mark.parametrize("expression, attendu", [
    ("le mois dernier", (date(2026, 11, 1), date(2026, 11, 30))),
    ("ce mois-ci", (date(2026, 12, 1), date(2026, 12, 22))),
    ("cette semaine", (date(2026, 12, 21), date(2026, 12, 22))),
    ("la semaine dernière", (date(2026, 12, 14), date(2026, 12, 20))),
    ("septembre 2026", (date(2026, 9, 1), date(2026, 9, 30))),
    ("le mois de février", (date(2026, 2, 1), date(2026, 2, 28))),
    ("du 1er au 15 février", (date(2026, 2, 1), date(2026, 2, 15))),
    ("du 28 novembre au 3 décembre 2026", (date(2026, 11, 28), date(2026, 12, 3))),
    ("l'année dernière", (date(2025, 1, 1), date(2025, 12, 31))),
    ("le trimestre dernier", (date(2026, 7, 1), date(2026, 9, 30))),
    ("2025", (date(2025, 1, 1), date(2025, 12, 31))),
    ("du 01/11/2026 au 30/11/2026", (date(2026, 11, 1), date(2026, 11, 30))),
])
def test_periodes(expression, attendu):
    assert resolve_period(expression, MARDI) == attendu


@pytest.mark.parametrize("expression", ["récemment", "depuis le 15 février", "les derniers temps", ""])
def test_periode_non_resoluble(expression):
    assert resolve_period(expression, MARDI) is None


# --- lecture de la demande entière (quand le modèle n'a pas recopié l'expression) ---

def test_echeance_lue_dans_la_demande():
    assert scan_due("Crée une tâche pour Sara : relancer le client Atlas avant vendredi",
                    MARDI) == date(2026, 12, 25)
    assert scan_due("Préparer la réunion de jeudi avant mercredi", MARDI) == date(2026, 12, 23)
    assert scan_due("Préparer la réunion de jeudi ou de vendredi", MARDI) is None
    assert scan_due("Appeler le fournisseur", MARDI) is None


def test_periode_lue_dans_la_demande():
    assert scan_period("Fais-moi un rapport pour le mois dernier", MARDI) == (
        date(2026, 11, 1), date(2026, 11, 30))
    assert scan_period("Rapport des ventes", MARDI) is None


# --- application à l'intention du routeur ---

def test_expression_du_modele_convertie_par_le_code():
    intent = _task("Relancer Atlas avant vendredi", date_text="avant vendredi")
    assert intent.entities.due_date == date(2026, 12, 25) and intent.missing_fields == []


def test_la_date_calculee_par_le_modele_est_remplacee():
    """Le modèle a calculé lui-même une date fausse : le code refait le calcul."""
    intent = _task("Relancer Atlas avant vendredi", due_date=date(2026, 12, 29))
    assert intent.entities.due_date == date(2026, 12, 25)
    intent = _task("Relancer Atlas avant vendredi", date_text="vendredi", due_date=date(2026, 12, 24))
    assert intent.entities.due_date == date(2026, 12, 25)


def test_date_explicite_de_l_utilisateur_conservee():
    intent = _task("Relancer Atlas pour le 3 mars 2027", due_date=date(2027, 3, 3))
    assert intent.entities.due_date == date(2027, 3, 3) and intent.missing_fields == []


def test_expression_non_resolue_on_demande_a_l_utilisateur():
    intent = _task("Relancer Atlas avant les vacances", date_text="avant les vacances")
    assert intent.entities.due_date is None and intent.missing_fields == ["due_date"]


def test_date_du_modele_sans_rien_dans_la_demande_on_demande():
    intent = _task("Relancer Atlas rapidement", due_date=date(2026, 12, 24))
    assert intent.entities.due_date is None and intent.entities.date_text == UNSPECIFIED
    assert intent.missing_fields == ["due_date"]


def test_tache_sans_date_reste_complete():
    intent = _task("Relancer Atlas")
    assert intent.entities.due_date is None and intent.missing_fields == []


def test_periode_du_rapport_calculee_par_le_code():
    intent = _report("Rapport des ventes du mois dernier", date_text="le mois dernier")
    assert (intent.entities.period_start, intent.entities.period_end) == (
        date(2026, 11, 1), date(2026, 11, 30))
    assert intent.missing_fields == []


def test_periode_inventee_par_le_modele_effacee():
    intent = _report("Génère le rapport des ventes", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30))
    assert intent.missing_fields == ["period_start", "period_end"]


def test_periode_explicite_conservee():
    intent = _report("Rapport des ventes du 3 au 9 novembre 2026", period_start=date(2026, 11, 3),
                     period_end=date(2026, 11, 9))
    assert (intent.entities.period_start, intent.entities.period_end) == (
        date(2026, 11, 3), date(2026, 11, 9))


def test_autres_intentions_inchangees():
    intent = Intent(intent=IntentType.SEND_EMAIL, confidence=0.9,
                    entities=Entities(recipient_email="a@exemple.com", description="Réunion de jeudi"))
    assert apply_dates(intent, "Confirme la réunion de jeudi", MARDI) == intent
