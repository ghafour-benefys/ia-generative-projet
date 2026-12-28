"""L'interface Streamlit se lance sans erreur, sur ses trois pages."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.main import app

UI = str(Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py")
PAGES = ["Assistant", "Validations", "Journal"]


@pytest.fixture
def api_client(monkeypatch):
    """Branche les appels httpx de l'interface sur l'API de test."""
    monkeypatch.setenv("API_URL", "http://api.test")
    with TestClient(app) as client:
        def fake_request(method, url, timeout=None, verify=True, **kwargs):
            return client.request(method, url.removeprefix("http://api.test"), **kwargs)

        monkeypatch.setattr(httpx, "request", fake_request)
        yield client


def _run(page=None):
    at = AppTest.from_file(UI, default_timeout=30).run()
    if page:
        at.sidebar.radio[0].set_value(page).run()
    return at


@pytest.mark.parametrize("page", PAGES)
def test_pages_sans_erreur_meme_si_l_api_est_injoignable(monkeypatch, page):
    monkeypatch.setenv("API_URL", "http://127.0.0.1:9")
    at = _run(page)
    assert not at.exception
    assert at.header[0].value == page
    assert at.sidebar.radio[0].options == PAGES


def test_assistant_traite_une_demande(api_client):
    at = _run()
    at.chat_input[0].set_value("Crée une tâche pour Sara : relancer le client Atlas").run()
    assert not at.exception and not at.error
    messages = [m.markdown[0].value for m in at.chat_message]
    assert messages[0].startswith("Crée une tâche") and len(messages) == 2
    assert any("tasks.create" in m.value for m in at.markdown)


def test_validations_compteur_et_approbation(api_client):
    api_client.post("/requests", json={
        "message": "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion"})
    at = _run("Validations")
    assert not at.exception and at.metric[0].value == "1"
    assert at.subheader[0].value == "Envoyer un email à karim.haddad@exemple.com"
    next(b for b in at.button if b.label == "Approuver").click().run()
    at.run()  # le clic se termine par st.rerun() : on rejoue le script comme le ferait le navigateur
    assert not at.exception and at.metric[0].value == "0"
    assert api_client.get("/approvals").json() == []


def test_journal_affiche_la_chronologie(api_client):
    request_id = api_client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"}
                                 ).json()["request_id"]
    at = _run("Journal")
    at.text_input[0].set_value(request_id).run()
    assert not at.exception and not at.error
    assert at.metric[0].label == "Durée moyenne des appels au LLM"
    assert len(at.expander) == 5


# --- retouches de la page Assistant -----------------------------------------------------------

ENVOI = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"
CONTACT = "Passe le statut du contact 3 à inactif"
VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}


@pytest.fixture
def sans_relance(monkeypatch):
    """Neutralise l'attente et la relance périodique de la page (une demande en cours la rejoue)."""
    import time

    import streamlit

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    monkeypatch.setattr(streamlit, "rerun", lambda *args, **kwargs: None)


def _bulles(at):
    return [m.markdown[0].value for m in at.chat_message]


def _texte(at):
    return "\n".join(m.value for m in at.markdown)


def _reprendre(at, request_id):
    champ = next(t for t in at.sidebar.text_input if t.label.startswith("Reprendre"))
    champ.set_value(request_id).run()


def _decider(api_client, decision):
    approval_id = api_client.get("/approvals").json()[0]["id"]
    reponse = api_client.post(f"/approvals/{approval_id}/decision", json={"decision": decision},
                              headers=VALIDATEUR)
    assert reponse.status_code == 200


def test_assistant_attente_decrite_en_clair_et_bouton_vers_validations(api_client, sans_relance):
    api_client.post("/requests", json={"message": CONTACT})
    at = _run()
    at.chat_input[0].set_value(ENVOI).run()
    assert not at.exception and not at.error
    assert _bulles(at)[1] == "Envoyer un email à karim.haddad@exemple.com — en attente de validation"
    assert "Une action sensible attend" not in _texte(at)
    next(b for b in at.button if b.label == "Ouvrir la page Validations").click().run()
    assert at.header[0].value == "Validations" and at.metric[0].value == "2"
    assert [s.value for s in at.subheader] == ["Envoyer un email à karim.haddad@exemple.com"]
    next(b for b in at.button if b.label == "Voir toutes les validations").click().run()
    assert len(at.subheader) == 2


def test_assistant_confirmation_precise_d_une_modification(api_client, sans_relance):
    request_id = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    _decider(api_client, "approve")
    at = _run()
    _reprendre(at, request_id)
    assert _bulles(at) == [CONTACT, "Contact n° 3 (Claire Dupont) : statut actif → inactif."]
    assert "a été mis à jour" not in _texte(at)


def test_assistant_email_envoye_avec_la_mention_simulation(api_client, sans_relance):
    request_id = api_client.post("/requests", json={"message": ENVOI}).json()["request_id"]
    _decider(api_client, "approve")
    at = _run()
    _reprendre(at, request_id)
    assert "Email envoyé (simulation) à karim.haddad@exemple.com" in _bulles(at)[1]


def test_assistant_raisonnement_sous_chaque_demande(api_client, sans_relance):
    at = _run()
    at.chat_input[0].set_value("Crée une tâche pour Sara : relancer le client Atlas").run()
    at.chat_input[0].set_value(ENVOI).run()
    blocs = [e for e in at.expander if e.label == "Raisonnement de l'agent"]
    assert len(blocs) == 2
    premier = "\n".join(m.value for m in blocs[0].markdown)
    assert "Intention détectée" in premier and "creer_tache" in premier
    assert "assignee" in premier and "Sara" in premier
    assert "tasks.create" in premier and "risque moyen" in premier and "faite" in premier
    second = "\n".join(m.value for m in blocs[1].markdown)
    assert "email.send" in second and "risque élevé" in second
    assert "en attente de validation" in second


def test_assistant_affiche_une_etape_retiree_avec_sa_raison(api_client, sans_relance):
    from app.db.audit import log_event
    from app.db.session import session_scope

    request_id = api_client.post(
        "/requests", json={"message": "Crée une tâche : appeler Atlas"}).json()["request_id"]
    with session_scope() as db:
        log_event(db, request_id, "planner", "plan_step_dropped",
                  {"step_id": 2, "tool": "email.send", "args": {},
                   "reason": "outil non permis pour une demande « creer_tache »"})
    at = _run()
    _reprendre(at, request_id)
    texte = _texte(at)
    assert "retirée" in texte and "email.send" in texte
    assert "outil non permis pour une demande « creer_tache »" in texte


def test_assistant_indicateur_de_progression_pendant_le_traitement(api_client, sans_relance):
    from app.db.requests import create_request

    request_id = create_request("Crée une tâche : appeler Atlas", "chat", "demo")
    at = _run()
    _reprendre(at, request_id)
    assert not at.exception
    assert at.status[0].label.startswith("Analyse de la demande")
    etapes = "\n".join(m.value for m in at.status[0].markdown)
    for etape in ("Analyse de la demande", "Préparation du plan", "Exécution"):
        assert etape in etapes


@pytest.mark.parametrize("page", PAGES)
def test_bandeau_de_simulation_sur_chaque_page(api_client, page):
    at = _run(page)
    assert any("simulés" in c.value for c in at.caption)


# --- rôles : profils de démonstration ---------------------------------------------------------

JETONS = ("jeton-validateur-test", "jeton-utilisateur-test")
BOUTONS = {"Approuver", "Modifier et approuver", "Refuser"}


def _profil(at, nom):
    choix = at.sidebar.selectbox[0]
    choix.set_value(next(i for i, label in enumerate(choix.options) if label.startswith(nom))).run()


def _tout_le_texte(at):
    """Tout ce que la page peut montrer : textes, champs de saisie, listes de choix."""
    textes = [e.value for kind in ("markdown", "caption", "text", "info", "warning", "error",
                                   "subheader", "text_input", "text_area", "code")
              for e in getattr(at, kind)]
    options = [o for kind in ("selectbox", "radio") for e in getattr(at, kind) for o in e.options]
    return "\n".join(str(t) for t in textes + options)


def test_profils_lus_dans_user_tokens_sans_champ_de_jeton(api_client):
    at = _run()
    assert at.sidebar.selectbox[0].label == "Profil"
    assert at.sidebar.selectbox[0].options == ["Chef — profil validateur", "Sara — profil utilisateur"]
    assert not [t for t in at.sidebar.text_input if "dentifiant utilisateur" in t.label]
    at = _run("Validations")
    assert not [t for t in at.text_input if "eton" in t.label]


@pytest.mark.parametrize("page", PAGES)
def test_aucun_jeton_a_l_ecran(api_client, page):
    api_client.post("/requests", json={"message": ENVOI})
    for nom in ("Chef", "Sara"):
        at = _run(page)
        _profil(at, nom)
        assert not at.exception
        assert not [jeton for jeton in JETONS if jeton in _tout_le_texte(at)]


def test_demande_envoyee_au_nom_du_profil_choisi(api_client, sans_relance):
    at = _run()
    _profil(at, "Sara")
    at.chat_input[0].set_value("Crée une tâche : appeler Atlas").run()
    assert not at.exception and not at.error
    request_id = at.session_state.request_id
    assert api_client.get(f"/requests/{request_id}").json()["user_id"] == "sara"


def test_chaque_profil_a_son_fil_de_discussion(api_client, sans_relance):
    at = _run()
    _profil(at, "Sara")
    at.chat_input[0].set_value("Crée une tâche : appeler Atlas").run()
    assert len(at.chat_message) == 2
    _profil(at, "Chef")
    assert len(at.chat_message) == 0
    _profil(at, "Sara")
    assert len(at.chat_message) == 2


def test_utilisateur_simple_voit_les_validations_en_lecture_seule(api_client):
    api_client.post("/requests", json={"message": ENVOI, "user_id": "sara"})
    at = _run("Validations")
    _profil(at, "Sara")
    assert not at.exception and at.metric[0].value == "1"
    assert at.subheader[0].value == "Envoyer un email à karim.haddad@exemple.com"
    assert not BOUTONS & {b.label for b in at.button}
    assert not at.text_area
    assert any("lecture seule" in i.value for i in at.info)
    assert api_client.get("/approvals").json()[0]["status"] == "pending"


def test_validateur_decide_avec_son_propre_jeton(api_client):
    api_client.post("/requests", json={"message": CONTACT, "user_id": "sara"})
    at = _run("Validations")
    _profil(at, "Chef")
    assert BOUTONS <= {b.label for b in at.button}
    next(b for b in at.button if b.label == "Refuser").click().run()
    at.run()
    assert not at.exception and not at.error
    decided = api_client.get("/approvals", params={"status": "all"}).json()[0]
    assert decided["status"] == "rejected" and decided["decided_by"] == "chef"


def test_sans_user_tokens_personne_ne_peut_decider_depuis_l_interface(api_client, monkeypatch):
    monkeypatch.setenv("USER_TOKENS", "")
    api_client.post("/requests", json={"message": CONTACT})
    at = _run("Validations")
    assert not at.exception
    assert at.sidebar.selectbox[0].options == ["Démo — sans jeton"]
    assert not BOUTONS & {b.label for b in at.button}


def test_route_de_decision_refusee_a_un_utilisateur_simple(api_client):
    """Le contrôle réel est côté API : appel direct de la route avec le jeton d'un utilisateur."""
    from app.db.models import Contact
    from app.db.session import session_scope

    api_client.post("/requests", json={"message": CONTACT, "user_id": "sara"})
    approval_id = api_client.get("/approvals").json()[0]["id"]
    for decision in ("approve", "edit", "reject"):
        reponse = api_client.post(
            f"/approvals/{approval_id}/decision", headers={"X-User-Token": JETONS[1]},
            json={"decision": decision, "edited_args": {"record_type": "contact", "record_id": 3,
                                                        "fields": {"status": "prospect"}}})
        assert reponse.status_code == 403
        assert reponse.json()["detail"] == "Le rôle « validateur » est requis pour décider"
    assert api_client.get("/approvals").json()[0]["status"] == "pending"
    with session_scope() as db:
        assert db.get(Contact, 3).status == "actif"


# --- page Validations -------------------------------------------------------------------------


def test_menu_affiche_le_nombre_de_validations_en_attente(api_client):
    assert _run().sidebar.radio[0].options == PAGES
    api_client.post("/requests", json={"message": ENVOI})
    api_client.post("/requests", json={"message": CONTACT})
    assert _run().sidebar.radio[0].options == ["Assistant", "Validations (2)", "Journal"]


def test_validation_d_un_email_montre_tout_avant_de_decider(api_client):
    api_client.post("/requests", json={"message": ENVOI, "user_id": "sara"})
    item = api_client.get("/approvals").json()[0]
    at = _run("Validations")
    textes = [t.value for t in at.text]
    assert ENVOI in textes                                  # la demande d'origine, mot pour mot
    assert item["email"]["body"] in textes                  # le corps complet
    page = _tout_le_texte(at)
    assert "karim.haddad@exemple.com" in page and item["email"]["subject"] in page
    assert "Demandée par" in page and "sara" in page
    assert json.loads(at.text_area[0].value) == item["args"]     # arguments exacts, modifiables
    assert BOUTONS <= {b.label for b in at.button}
    assert [t.label for t in at.text_input if t.label == "Commentaire"] == ["Commentaire"]


def test_validation_d_une_modification_montre_avant_et_apres(api_client):
    api_client.post("/requests", json={"message": CONTACT})
    at = _run("Validations")
    assert at.subheader[0].value == "Modifier l'enregistrement contact n° 3"
    assert "statut : actif → inactif" in _tout_le_texte(at)
    avant, apres = at.json[0].value, at.json[1].value
    assert '"status":"actif"' in avant.replace(" ", "") and "Claire Dupont" in avant
    assert '"status":"inactif"' in apres.replace(" ", "")


def test_validation_d_une_suppression_porte_le_libelle_suppression(api_client):
    from app.db.models import Approval
    from app.db.requests import create_request, update_request
    from app.db.session import session_scope
    from app.tools.base import args_hash

    args = {"record_type": "contact", "record_id": 3}
    request_id = create_request("Supprime le contact 3", "chat", "sara")
    update_request(request_id, status="awaiting_approval")
    with session_scope() as db:
        db.add(Approval(request_id=request_id, step_id=1, tool="crm.delete", args=args,
                        args_hash=args_hash(args)))
    at = _run("Validations")
    assert not at.exception
    assert at.error[0].value.startswith("SUPPRESSION de l'enregistrement contact n° 3")
    assert "Claire Dupont" in at.error[0].value
    assert "Supprime le contact 3" in [t.value for t in at.text]


# --- page Journal -----------------------------------------------------------------------------


def _journal(api_client, decision):
    request_id = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    _decider(api_client, decision)
    at = _run("Journal")
    at.text_input[0].set_value(request_id).run()
    assert not at.exception
    return at, api_client.get("/audit", params={"request_id": request_id}).json()


def test_journal_chronologie_heure_acteur_evenement_duree(api_client):
    at, events = _journal(api_client, "approve")
    table = at.dataframe[0].value
    assert list(table.columns) == ["heure", "acteur", "événement", "détail", "durée"]
    assert len(table) == len(events) == len(at.expander)
    assert all(len(heure) == 8 and heure[2] == ":" for heure in table["heure"])
    assert "Routeur" in set(table["acteur"]) and "Validateur chef" in set(table["acteur"])
    assert "Appel au modèle" in set(table["événement"])


def test_journal_met_en_evidence_une_approbation(api_client):
    at, _ = _journal(api_client, "approve")
    assert any("Approbation" in s.value for s in at.success)
    assert any(e.startswith("🛡️") and "Approbation" in e for e in at.dataframe[0].value["événement"])
    assert at.metric[1].label == "Événements de sécurité" and at.metric[1].value == "1"


def test_journal_met_en_evidence_un_refus(api_client):
    at, _ = _journal(api_client, "reject")
    assert any("Refus" in e.value for e in at.error)
    assert any("🛡️" in e.label and "Refus" in e.label for e in at.expander)


# --- défauts relevés à l'écran pendant la relecture avec le vrai modèle -------------------------


def test_assistant_champ_de_saisie_annonce_la_reponse_attendue(api_client):
    at = _run()
    assert at.chat_input[0].placeholder.startswith("Votre demande")
    at.chat_input[0].set_value("Génère le rapport des ventes").run()
    assert not at.exception and len(at.chat_message) == 2
    assert at.chat_input[0].placeholder == "Votre réponse à la question"
    at.chat_input[0].set_value("du 2026-11-01 au 2026-11-30").run()
    assert at.chat_input[0].placeholder.startswith("Votre demande")
    assert _bulles(at)[-1].startswith("Rapport n° 1 généré : ventes, du 2026-11-01 au 2026-11-30")


def test_assistant_etape_refusee_qui_et_pourquoi_sans_repetition(api_client, sans_relance):
    request_id = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    _decider(api_client, "reject")
    at = _run()
    _reprendre(at, request_id)
    ligne = next(m.value for m in at.markdown if "crm.update" in m.value)
    assert "**refusée** (par chef)" in ligne and "↳ Refusé par le validateur" in ligne
    assert ligne.count("rien n'a été modifié") == 0


def test_journal_sans_duree_n_affiche_pas_de_tiret_final(api_client):
    at, _ = _journal(api_client, "approve")
    assert not [e.label for e in at.expander if e.label.endswith("— —")]
    assert any(e.label.endswith(" ms") or e.label.endswith(" s") for e in at.expander)


# --- défauts relevés pendant la vérification du 2026-12-24 -------------------------------------


@pytest.fixture
def navigateur(monkeypatch):
    """Le menu renvoie le libellé que le navigateur a gardé, même si le compteur a changé depuis.

    `AppTest` recalcule ce libellé à chaque envoi ; un vrai navigateur ne le fait pas.
    """
    from streamlit.testing.v1 import element_tree

    gardes, etat = {}, element_tree.Radio._widget_state

    def envoye(radio):
        ws = etat.fget(radio)
        if not isinstance(radio._value, element_tree.InitialValue):
            gardes[radio.id] = ws.string_value
        elif radio.proto.set_value:
            gardes[radio.id] = radio.proto.raw_value
        ws.string_value = gardes.setdefault(radio.id, ws.string_value)
        return ws

    monkeypatch.setattr(element_tree.Radio, "_widget_state", property(envoye))


def _clic(at, cle):
    next(b for b in at.button if b.key == cle).click().run()


def test_deux_decisions_de_suite_restent_sur_validations(api_client, navigateur):
    """Le libellé du menu change avec le compteur : la page et le clic suivant doivent survivre."""
    for _ in range(3):
        api_client.post("/requests", json={"message": CONTACT})
    premiere, deuxieme, derniere = [a["id"] for a in api_client.get("/approvals").json()]
    at = _run("Validations")
    for approval_id in (premiere, deuxieme):
        _clic(at, f"approval_{approval_id}_reject")
        at.run()
        assert not at.exception and at.header[0].value == "Validations"
    decisions = {a["id"]: a["status"] for a in
                 api_client.get("/approvals", params={"status": "all"}).json()}
    assert decisions == {premiere: "rejected", deuxieme: "rejected", derniere: "pending"}


def test_nouvelle_validation_pendant_la_lecture_ne_change_pas_de_page(api_client, navigateur):
    api_client.post("/requests", json={"message": CONTACT})
    at = _run("Validations")
    api_client.post("/requests", json={"message": ENVOI})
    premiere = api_client.get("/approvals").json()[0]["id"]
    _clic(at, f"approval_{premiere}_reject")
    at.run()
    assert at.header[0].value == "Validations"
    assert [a["id"] for a in api_client.get("/approvals").json()] == [premiere + 1]


def test_changement_de_page_garde_quand_le_compteur_change(api_client, navigateur):
    api_client.post("/requests", json={"message": CONTACT})
    at = _run("Validations")
    api_client.post("/requests", json={"message": ENVOI})
    at.sidebar.radio[0].set_value("Journal").run()
    assert at.header[0].value == "Journal"
    at.sidebar.radio[0].set_value("Assistant").run()
    assert at.header[0].value == "Assistant"


def _en_cours(api_client):
    from app.db.requests import create_request

    at = _run()
    _reprendre(at, create_request("Crée une tâche : appeler Atlas", "chat", "demo"))
    assert not at.exception
    return at


def test_encadre_de_progression_sans_coche_pendant_le_travail(api_client, sans_relance):
    assert _en_cours(api_client).status[0].state == "running"


def test_attente_modele_charge_message_habituel(api_client, sans_relance):
    legendes = [c.value for c in _en_cours(api_client).status[0].caption]
    assert legendes == ["Le modèle tourne sur cette machine : comptez de quelques secondes à une minute."]


def test_attente_modele_en_chargement_annoncee(api_client, sans_relance):
    from app import llm

    llm.begin_warmup()
    try:
        legendes = [c.value for c in _en_cours(api_client).status[0].caption]
    finally:
        llm.end_warmup()
    assert len(legendes) == 1
    assert "se charge" in legendes[0] and "dizaine de minutes" in legendes[0]


# --- vue Indicateurs de la page Journal ----------------------------------------------------

def _choix(at):
    """Sélecteur de vue de la page Journal."""
    return next(radio for radio in at.main.radio if radio.label == "Vue du journal")


def _vue(at, nom):
    _choix(at).set_value(nom).run()
    return at


def _indicateurs(at):
    """Valeur affichée de chaque indicateur, par libellé."""
    return {metric.label: metric.value for metric in at.metric}


def test_indicateurs_sans_aucune_demande(api_client):
    at = _run("Journal")
    assert not at.exception and not at.error
    assert _choix(at).options == ["Une demande", "Indicateurs"]
    _vue(at, "Indicateurs")
    assert "Aucune demande" in at.info[0].value and not at.metric


def test_indicateurs_affiches_avec_les_nombres_dont_ils_sont_tires(api_client):
    api_client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"})
    for decision in ("approve", "reject"):
        api_client.post("/requests", json={"message": CONTACT})
        approval_id = api_client.get("/approvals").json()[0]["id"]
        api_client.post(f"/approvals/{approval_id}/decision", headers=VALIDATEUR,
                        json={"decision": decision})
    at = _vue(_run("Journal"), "Indicateurs")
    assert not at.exception and not at.error
    values = _indicateurs(at)
    assert values["Demandes"] == "3" and values["Taux de relance"] == "0,0 %"
    assert values["Taux d'approbation"] == "50,0 %" and values["Taux de refus"] == "50,0 %"
    assert "1 sur 2 décision(s), dont 0 après modification" in [c.value for c in at.caption]


def test_indicateur_sans_mesure_affiche_un_tiret(api_client):
    api_client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"})
    values = _indicateurs(_vue(_run("Journal"), "Indicateurs"))
    assert values["Taux d'approbation"] == "—" and values["Taux d'échec des outils"] == "0,0 %"


# --- séparation des rôles ---------------------------------------------------------------------

def test_separation_des_roles_un_validateur_ne_peut_que_refuser_sa_demande(api_client, sans_relance,
                                                                           monkeypatch):
    monkeypatch.setenv("ROLE_SEPARATION", "true")
    at = _run()
    _profil(at, "Chef")
    at.chat_input[0].set_value(CONTACT).run()
    assert not at.exception and not at.error
    at = _run("Validations")
    _profil(at, "Chef")
    assert not at.exception and BOUTONS & {b.label for b in at.button} == {"Refuser"}
    assert any("un autre validateur doit l'approuver" in i.value for i in at.info)
    next(b for b in at.button if b.label == "Refuser").click().run()
    assert not at.error and api_client.get("/approvals").json() == []


def test_separation_des_roles_la_demande_d_un_autre_garde_les_trois_boutons(api_client, sans_relance,
                                                                            monkeypatch):
    monkeypatch.setenv("ROLE_SEPARATION", "true")
    at = _run()
    _profil(at, "Sara")
    at.chat_input[0].set_value(CONTACT).run()
    at = _run("Validations")
    _profil(at, "Chef")
    assert not at.exception and BOUTONS <= {b.label for b in at.button}


def test_separation_des_roles_reponse_a_une_question_envoyee_avec_le_jeton(api_client, sans_relance,
                                                                           monkeypatch):
    monkeypatch.setenv("ROLE_SEPARATION", "true")
    at = _run()
    _profil(at, "Sara")
    at.chat_input[0].set_value("Crée une tâche").run()
    at.run()
    at.chat_input[0].set_value("Relancer Atlas").run()
    assert not at.exception and not at.error
    assert api_client.get(f"/requests/{at.session_state.request_id}").json()["status"] != "clarifying"


def test_la_vue_du_journal_est_retenue_par_le_serveur(api_client):
    """Un choix gardé par le navigateur seul était perdu si l'on cliquait avant la fin du chargement."""
    api_client.post("/requests", json={"message": CONTACT})
    at = _vue(_run("Journal"), "Indicateurs")
    at.run()
    assert _choix(at).value == "Indicateurs" and _indicateurs(at)["Demandes"] == "1"


def test_l_identifiant_saisi_survit_au_passage_par_les_indicateurs(api_client):
    request_id = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    at = _run("Journal")
    at.main.text_input[0].set_value(request_id).run()
    _vue(_vue(at, "Indicateurs"), "Une demande")
    assert at.main.text_input[0].value == request_id and len(at.dataframe) == 1


def test_le_journal_rouvert_montre_la_derniere_demande(api_client, sans_relance):
    ancien = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    at = _run("Journal")
    at.main.text_input[0].set_value(ancien).run()
    _vue(at, "Indicateurs")
    at.sidebar.radio[0].set_value("Assistant").run()
    at.chat_input[0].set_value("Crée une tâche : appeler Atlas").run()
    at.sidebar.radio[0].set_value("Journal").run()
    assert at.main.text_input[0].value == at.session_state.request_id != ancien


# --- visibilité : progression, rapport, exemples, comparaison, filtres, graphiques ----------------

RAPPORT = "Génère le rapport des ventes du 2026-11-01 au 2026-11-30"
EXTERNE = "Envoie un email à claire.dupont@atlas.fr pour confirmer la réunion"


def _bouton(at, libelle):
    return next(b for b in at.button if b.label == libelle)


def _telechargements(at):
    return {b.label: b for b in at.get("download_button")}


def _en_attente(api_client, message):
    api_client.post("/requests", json={"message": message, "user_id": "sara"})
    at = _run("Validations")
    _profil(at, "Chef")
    assert not at.exception
    return at, api_client.get("/approvals").json()[0]


def test_progression_nomme_le_noeud_actif(api_client, sans_relance):
    at = _en_cours(api_client)
    lignes = [m.value for m in at.status[0].markdown]
    assert "`router`" in next(ligne for ligne in lignes if ligne.startswith("⏳"))
    assert all(any(f"`{noeud}`" in ligne for ligne in lignes) for noeud in ("planner", "worker", "summarizer"))


def test_attente_de_validation_noeud_approval_sans_bloquer_la_page(api_client, monkeypatch):
    """Sans `sans_relance` : la page ne dort plus et ne se relance plus en boucle."""
    import time

    pause = time.sleep
    monkeypatch.setattr(time, "sleep", lambda seconds: pause(seconds) if seconds < 1 else
                        pytest.fail("la page ne doit pas dormir"))
    at = _run()
    at.chat_input[0].set_value(CONTACT).run()
    assert not at.exception
    assert any("✋ `approval`" in c.value for c in at.caption)


def test_rapport_affiche_et_telechargeable(api_client, sans_relance):
    at = _run()
    at.chat_input[0].set_value(RAPPORT).run()
    contenu = api_client.get(f"/requests/{at.session_state.request_id}").json()["results"][0]["result"][
        "content_md"]
    apercu = next(e for e in at.expander if e.label == "Aperçu du rapport n° 1")
    assert contenu.strip() in [m.value for m in apercu.markdown]
    assert "Télécharger le rapport (.md)" in _telechargements(at)


def test_cinq_exemples_en_un_clic(api_client, sans_relance):
    at = _run()
    exemples = [b for b in at.sidebar.button if (b.key or "").startswith("example_")]
    assert len(exemples) == 5
    exemples[3].click().run()
    assert not at.exception and _bulles(at)[0] == CONTACT
    assert api_client.get("/approvals").json()[0]["tool"] == "crm.update"


def test_exemple_du_rapport_propose_la_reponse_et_bloque_les_autres(api_client):
    at = _run()
    next(b for b in at.sidebar.button if b.key == "example_1").click().run()
    assert at.chat_input[0].placeholder == "Votre réponse à la question"
    assert all(b.disabled for b in at.sidebar.button if (b.key or "").startswith("example_"))
    next(b for b in at.sidebar.button if b.key == "answer_period").click().run()
    assert _bulles(at)[-1].startswith("Rapport n° 1 généré")


def test_modification_tableau_avant_apres(api_client):
    at, _ = _en_attente(api_client, CONTACT)
    table = at.dataframe[0].value
    assert list(table.columns) == ["champ", "avant", "après"]
    assert table.values.tolist() == [["statut", "actif", "inactif"]]


def test_formulaire_guide_modifie_puis_approuve(api_client):
    at, item = _en_attente(api_client, CONTACT)
    assert not at.text_area                                       # pas de JSON à écrire
    next(s for s in at.selectbox if s.label == "Statut").set_value("prospect").run()
    assert _bouton(at, "Approuver").disabled                      # il enverrait la version d'origine
    _bouton(at, "Modifier et approuver").click().run()
    decision = api_client.get("/approvals", params={"status": "all"}).json()[0]
    assert decision["status"] == "edited" and decision["args"] == {**item["args"], "fields": {"status": "prospect"}}
    assert api_client.get(f"/requests/{item['request_id']}").json()["status"] == "done"


def test_formulaire_guide_sans_modification_approuve_les_arguments_d_origine(api_client):
    at, item = _en_attente(api_client, CONTACT)
    _bouton(at, "Approuver").click().run()
    decision = api_client.get("/approvals", params={"status": "all"}).json()[0]
    assert decision["status"] == "approved" and decision["args"] == item["args"]


def test_formulaire_repli_en_json(api_client):
    at, item = _en_attente(api_client, CONTACT)
    next(t for t in at.toggle if t.label == "Modifier en JSON").set_value(True).run()
    assert json.loads(at.text_area[0].value) == item["args"]
    at.text_area[0].set_value("{").run()
    _bouton(at, "Modifier et approuver").click().run()
    assert any("JSON invalide" in e.value for e in at.error)
    assert api_client.get("/approvals").json()[0]["status"] == "pending"


def test_motif_de_refus_enregistre(api_client):
    at, item = _en_attente(api_client, CONTACT)
    next(t for t in at.text_input if t.label == "Commentaire").set_value("mauvais contact").run()
    _bouton(at, "Refuser").click().run()
    decision = api_client.get("/approvals", params={"status": "all"}).json()[0]
    assert (decision["status"], decision["comment"]) == ("rejected", "mauvais contact")


@pytest.mark.parametrize("message, externe", [(EXTERNE, True), (ENVOI, False)])
def test_email_destinataire_externe_signale(api_client, message, externe):
    at, item = _en_attente(api_client, message)
    assert item["external_recipient"] is externe
    assert any("Destinataire externe" in w.value for w in at.warning) is externe
    assert "risque élevé" in _texte(at)


def test_utilisateur_simple_voit_la_comparaison_sans_formulaire(api_client):
    at, _ = _en_attente(api_client, CONTACT)
    _profil(at, "Sara")
    assert len(at.dataframe) == 1
    assert not BOUTONS & {b.label for b in at.button}
    assert not at.toggle and not at.text_area and not at.main.selectbox and not at.main.text_input


def _filtre(at, libelle):
    return next(m for m in at.multiselect if m.label == libelle)


def test_journal_filtres(api_client):
    at, events = _journal(api_client, "approve")
    _filtre(at, "Acteur").set_value(["Routeur"]).run()
    attendu = [e for e in events if e["actor_label"] == "Routeur"]
    assert len(at.dataframe[0].value) == len(at.expander) == len(attendu) < len(events)
    _filtre(at, "Acteur").set_value([]).run()
    _filtre(at, "Événement").set_value(["Outil exécuté"]).run()
    assert set(at.dataframe[0].value["événement"]) == {"Outil exécuté"}
    _filtre(at, "Événement").set_value([]).run()
    at.toggle[0].set_value(True).run()
    assert len(at.dataframe[0].value) == 1 and "🛡️" in at.dataframe[0].value["événement"][0]
    _filtre(at, "Acteur").set_value(["Routeur"]).run()
    assert not at.dataframe and any("Aucun événement ne correspond" in i.value for i in at.info)


def test_journal_filtres_gardes_apres_les_indicateurs(api_client):
    at, _ = _journal(api_client, "approve")
    _filtre(at, "Acteur").set_value(["Routeur"]).run()
    _vue(_vue(at, "Indicateurs"), "Une demande")
    assert _filtre(at, "Acteur").value == ["Routeur"]


def test_journal_export_boutons(api_client):
    at, _ = _journal(api_client, "approve")
    assert {"Tout exporter (JSON)", "Tout exporter (CSV)"} <= set(_telechargements(at))


def test_export_csv_complet_et_sans_formule(monkeypatch, api_client):
    """Une cellule qui commence par « = » serait exécutée par un tableur."""
    import csv
    import io
    import runpy

    monkeypatch.setenv("API_URL", "http://api.test")
    request_id = api_client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"}
                                 ).json()["request_id"]
    events = api_client.get("/audit", params={"request_id": request_id}).json()
    events[0]["summary"] = "=1+1"
    export = runpy.run_path(UI, run_name="ui")["audit_csv"](events).decode("utf-8-sig")
    lignes = list(csv.DictReader(io.StringIO(export), delimiter=";"))
    assert len(lignes) == len(events) and lignes[0]["détail"] == "'=1+1"
    assert json.loads(lignes[0]["contenu"]) == events[0]["payload"]


def test_indicateurs_graphiques_et_tableaux(api_client):
    api_client.post("/requests", json={"message": CONTACT})
    _decider(api_client, "reject")
    at = _vue(_run("Journal"), "Indicateurs")
    assert not at.exception
    titres = {m.value for m in at.markdown}
    assert {"**Durée des appels au modèle, par agent**", "**Décisions des validateurs**",
            "**Demandes par jour**"} <= titres
    assert len(at.get("arrow_vega_lite_chart")) + len(at.get("vega_lite_chart")) == 3   # aucun outil appelé
    assert next(e for e in at.expander if e.label == "Chiffres des graphiques").dataframe


@pytest.mark.parametrize("adresse, verifie", [("http://127.0.0.1:9", False), ("https://127.0.0.1:9", True)])
def test_certificats_verifies_des_que_l_adresse_est_en_https(monkeypatch, adresse, verifie):
    import runpy

    monkeypatch.setenv("API_URL", adresse)
    assert runpy.run_path(UI, run_name="ui")["VERIFY"] is verifie


def test_adresse_de_l_api_par_defaut_en_ipv4():
    assert 'os.environ.get("API_URL", "http://127.0.0.1:8000")' in Path(UI).read_text(encoding="utf-8")
