"""Interface Streamlit : Assistant, Validations, Journal."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import httpx
import streamlit as st

# 127.0.0.1 et non « localhost » : sous Windows, « localhost » est d'abord essayé en IPv6, où l'API
# n'écoute pas, et chaque appel perd environ deux secondes.
API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/")
ROLE_VALIDATOR = "validateur"
ROLES = ("utilisateur", ROLE_VALIDATOR)
NO_PROFILE = {"user_id": "demo", "role": None, "token": ""}
POLL_SECONDS = 2
FINAL_STATUSES = {"done", "rejected", "failed"}
STATUS_LABELS = {
    "received": "reçue", "clarifying": "question en attente", "planned": "planifiée",
    "awaiting_approval": "en attente de validation", "running": "en cours",
    "done": "terminée", "rejected": "refusée", "failed": "en échec",
}
SIMULATION = ("Démonstration — les emails et les applications métier (CRM, tâches, rapports) sont "
              "simulés : aucun email ne quitte cette machine.")
DOMAINS = {"email": "emails", "tasks": "tâches", "crm": "CRM"}
RISKS = {"faible": ":green-background[risque faible]", "moyen": ":orange-background[risque moyen]",
         "eleve": ":red-background[risque élevé]"}
STATE_ICONS = {"en attente": "⏳", "en attente de validation": "✋", "approuvée": "✅",
               "faite": "✔️", "refusée": "⛔", "retirée": "🚫", "en échec": "❌"}
STAGE_ICONS = {"fait": "✔️", "en cours": "⏳", "à venir": "▫️"}
DECISIONS = {"approved": "approuvée", "edited": "modifiée puis approuvée"}
REASONING = "Raisonnement de l'agent"
SHIELD = "🛡️"
SECURITY_BOXES = {"approbation": st.success, "refus": st.error, "valeur_rejetee": st.warning,
                  "etape_retiree": st.warning, "plan_refuse": st.warning}
REFUSALS = ("rejected", "expired")
WAIT_HINT = "Le modèle tourne sur cette machine : comptez de quelques secondes à une minute."
LOAD_HINT = "Le modèle se charge en mémoire : cela peut prendre une dizaine de minutes."


def api(method: str, path: str, **kwargs: object) -> object | None:
    """Appelle l'API ; affiche l'erreur et renvoie `None` en cas d'échec."""
    try:
        response = httpx.request(method, f"{API_URL}{path}", timeout=30, **kwargs)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        st.error(f"Erreur de l'API ({exc.response.status_code}) : {exc.response.text}")
        return None
    except httpx.HTTPError as exc:
        st.error(f"API injoignable ({API_URL}) : {exc}")
        return None
    return response.json()


def pending_count() -> int:
    """Nombre de validations en attente."""
    try:
        response = httpx.request("GET", f"{API_URL}/approvals", params={"status": "pending"}, timeout=10)
        response.raise_for_status()
    except httpx.HTTPError:
        return 0
    return len(response.json())


def wait_hint() -> str:
    """Message d'attente : dit si le modèle est encore en cours de chargement.

    Une panne de `/health` ne s'affiche pas ici : la demande elle-même la signalera.
    """
    try:
        loading = httpx.request("GET", f"{API_URL}/health", timeout=10).json()["llm"] == "loading"
    except (httpx.HTTPError, ValueError, KeyError):
        return WAIT_HINT
    return LOAD_HINT if loading else WAIT_HINT


def show_data_source() -> None:
    """Dit si les actions sont simulées ou si elles touchent de vrais services, d'après l'API."""
    try:
        connectors = httpx.request("GET", f"{API_URL}/health", timeout=10).json().get("connectors", {})
    except (httpx.HTTPError, ValueError):
        st.caption("API injoignable : impossible de dire si les services sont simulés ou réels.")
        return
    real = [f"{DOMAINS.get(name, name)} ({item['mode']}{', incomplet' if item['state'] != 'configured' else ''})"
            for name, item in connectors.items() if item["mode"] != "simulated"]
    if real:
        st.warning(f"Services réels actifs : {', '.join(real)}. Les actions ont un effet réel ; le reste est simulé.")
    else:
        st.caption(SIMULATION)


def load_profiles() -> list[dict]:
    """Profils de démonstration lus dans `USER_TOKENS` (`identifiant:rôle:jeton,…`).

    Le jeton reste dans ce dictionnaire : il n'est jamais affiché, seulement envoyé à l'API
    dans l'en-tête `X-User-Token` au moment d'une décision.
    """
    entries = [[part.strip() for part in entry.split(":", 2)]
               for entry in os.environ.get("USER_TOKENS", "").split(",")]
    profiles = [{"user_id": entry[0], "role": entry[1], "token": entry[2]}
                for entry in entries if len(entry) == 3 and all(entry) and entry[1] in ROLES]
    return profiles or [NO_PROFILE]


def profile_label(profile: dict) -> str:
    """Libellé d'un profil : prénom et rôle, jamais le jeton."""
    if profile["role"] is None:
        return "Démo — sans jeton"
    return f"{profile['user_id'].capitalize()} — profil {profile['role']}"


def choose_profile() -> dict:
    """Choix du profil dans la barre latérale ; seul son libellé est envoyé au navigateur."""
    profiles = load_profiles()
    index = st.sidebar.selectbox("Profil", range(len(profiles)), key="profile",
                                 format_func=lambda i: profile_label(profiles[i]))
    return profiles[index]


def token_headers() -> dict:
    """En-tête portant le jeton du profil courant ; il reste côté serveur."""
    return {"X-User-Token": st.session_state.current["token"]}


def is_own_request(item: dict) -> bool:
    """Vrai si la séparation des rôles interdit au profil courant de valider cette demande."""
    author = (item.get("requested_by") or "").strip().casefold()
    return bool(item.get("role_separation")) and author == st.session_state.current["user_id"].casefold()


def can_decide() -> bool:
    """Vrai si le profil courant porte le rôle « validateur »."""
    return st.session_state.current["role"] == ROLE_VALIDATOR


def thread() -> list[dict]:
    """Fil de discussion du profil courant : chaque profil a le sien."""
    threads = st.session_state.setdefault("threads", {})
    return threads.setdefault(st.session_state.current["user_id"], [])


def new_exchange(request_id: str, message: str | None) -> dict:
    """Un échange du fil : une demande, ses questions et réponses, son dernier état connu."""
    turns = [{"role": "user", "content": message}] if message else []
    return {"request_id": request_id, "turns": turns, "awaiting_reply": False,
            "sent_at": time.time() if message else None, "detail": None}


def send_message(text: str) -> None:
    """Répond à la question en attente du dernier échange, sinon soumet une nouvelle demande."""
    exchanges = thread()
    last = exchanges[-1] if exchanges else None
    if last and last["awaiting_reply"]:
        if api("POST", f"/requests/{last['request_id']}/reply", json={"message": text},
               headers=token_headers()):
            last["turns"].append({"role": "user", "content": text})
            last["awaiting_reply"], last["sent_at"] = False, time.time()
        return
    user_id = st.session_state.current["user_id"]
    result = api("POST", "/requests", json={"message": text, "channel": "chat", "user_id": user_id},
                 headers=token_headers())
    if result:
        exchanges.append(new_exchange(result["request_id"], text))


def resume_exchange(request_id: str) -> None:
    """Ajoute au fil une demande existante, désignée par son identifiant."""
    exchanges = thread()
    if request_id and request_id not in [exchange["request_id"] for exchange in exchanges]:
        exchanges.append(new_exchange(request_id, None))


def load_detail(exchange: dict) -> dict | None:
    """État de la demande ; une demande terminée n'est plus relue."""
    known = exchange["detail"]
    if known is None or known["status"] not in FINAL_STATUSES:
        exchange["detail"] = api("GET", f"/requests/{exchange['request_id']}") or known
    return exchange["detail"]


def note_turns(exchange: dict, detail: dict) -> None:
    """Complète le fil : message d'origine d'une demande reprise, question posée par l'agent."""
    if not exchange["turns"]:
        exchange["turns"].append({"role": "user", "content": detail["raw_message"]})
    if detail["status"] == "clarifying" and detail["question"] and not exchange["awaiting_reply"]:
        exchange["turns"].append({"role": "assistant", "content": detail["question"]})
        exchange["awaiting_reply"] = True


def open_validations(request_id: str) -> None:
    """Ouvre la page Validations sur les actions en attente de cette demande."""
    st.session_state.page = "Validations"
    st.session_state.focus_request = request_id


def show_waiting(detail: dict) -> None:
    """Action sensible en attente, décrite en clair, avec l'accès à la page Validations."""
    request_id = detail["request_id"]
    with st.chat_message("assistant"):
        st.markdown("\n\n".join(item["text"] for item in detail["display"]["waiting"]))
        st.button("Ouvrir la page Validations", key=f"open_{request_id}",
                  on_click=open_validations, args=(request_id,))


def show_progress(progress: dict, sent_at: float | None) -> None:
    """Indicateur de progression : étape en cours, étapes faites, temps écoulé.

    Sans bloc `with` : en sortant du bloc, Streamlit marque l'encadré « terminé » (une coche).
    """
    elapsed = f" ({int(time.time() - sent_at)} s)" if sent_at else ""
    box = st.status(f"{progress['current']}…{elapsed}", state="running", expanded=True)
    for stage in progress["stages"]:
        box.markdown(f"{STAGE_ICONS[stage['state']]} {stage['label']}")
    box.caption(wait_hint())


def show_answer(answer: str) -> None:
    """Réponse finale ; plusieurs confirmations sont présentées en liste."""
    lines = answer.split("\n")
    text = lines[0] if len(lines) == 1 else "\n".join(f"- {line}" for line in lines)
    st.chat_message("assistant").markdown(text)


def show_intent(intent: dict) -> None:
    """Intention détectée, confiance, informations extraites et informations manquantes."""
    st.markdown(f"**Intention détectée** : `{intent['intent']}` — confiance {intent['confidence']:.0%}")
    entities = {name: value for name, value in intent["entities"].items() if value}
    lines = [f"- `{name}` : {json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value}"
             for name, value in entities.items()]
    if lines:
        st.markdown("**Informations extraites**\n" + "\n".join(lines))
    if intent.get("missing_fields"):
        st.markdown("**Informations manquantes** : " + ", ".join(f"`{name}`"
                                                                 for name in intent["missing_fields"]))


def decided_by(approval: dict | None) -> str:
    """Qui a décidé : « (approuvée par karim) » pour une étape faite, « (par karim) » pour un refus."""
    if not approval:
        return ""
    if approval["status"] in REFUSALS:
        return f" (par {approval['decided_by']})"
    return f" ({DECISIONS.get(approval['status'], approval['status'])} par {approval['decided_by']})"


def step_line(step: dict) -> str:
    """Une étape du plan : numéro, action, outil, risque en couleur, état, décision et raison."""
    number = f"**{step['id']}.**" if step["id"] is not None else "**—**"
    risk = f" — {RISKS[step['risk']]}" if step["risk"] in RISKS else ""
    reason = f"  \n↳ {step['reason']}" if step["reason"] else ""
    return (f"{number} {STATE_ICONS.get(step['state'], '•')} {step['action']} — outil `{step['tool']}`"
            f"{risk} — **{step['state']}**{decided_by(step['approval'])}{reason}")


def show_steps(detail: dict) -> None:
    """Plan : liste numérotée des étapes, avec le résultat brut de chaque outil."""
    results = {step["id"]: step["result"] for step in (detail["plan"] or {}).get("steps", [])}
    steps = detail["display"]["steps"]
    if steps:
        summary = (detail["plan"] or {}).get("summary")
        st.markdown(f"**Plan** : {summary}" if summary else "**Plan**")
    for step in steps:
        st.markdown(step_line(step))
        if results.get(step["id"]):
            st.json(results[step["id"]], expanded=False)


def show_reasoning(detail: dict) -> None:
    """Bloc repliable : intention, informations extraites, plan, décisions prises par le code."""
    display = detail["display"]
    with st.expander(REASONING):
        st.caption(f"Demande `{detail['request_id']}` — statut : "
                   f"**{STATUS_LABELS.get(detail['status'], detail['status'])}**")
        if display["intent"]:
            show_intent(display["intent"])
        show_steps(detail)
        if display["notices"]:
            st.markdown("**Décisions prises par le code**\n" + "\n".join(
                f"- 🛡️ {notice['text']}" for notice in display["notices"]))


def show_exchange(exchange: dict) -> bool:
    """Affiche un échange ; renvoie vrai si la demande est encore en cours de traitement."""
    detail = load_detail(exchange)
    if detail:
        note_turns(exchange, detail)
    for turn in exchange["turns"]:
        st.chat_message(turn["role"]).markdown(turn["content"])
    if not detail:
        return False
    display = detail["display"]
    if display["waiting"]:
        show_waiting(detail)
    if display["progress"]:
        show_progress(display["progress"], exchange["sent_at"])
    if display["answer"]:
        show_answer(display["answer"])
    show_reasoning(detail)
    return detail["status"] not in FINAL_STATUSES and detail["status"] != "clarifying"


def page_assistant() -> None:
    """Page 1 : fil de discussion, progression, réponse et raisonnement de chaque demande."""
    st.header("Assistant")
    resume_exchange(st.sidebar.text_input("Reprendre une demande (identifiant)", key="resume_id").strip())
    exchanges = thread()
    awaiting = bool(exchanges) and exchanges[-1]["awaiting_reply"]
    prompt = st.chat_input("Votre réponse à la question" if awaiting else
                           "Votre demande (ex. « Crée une tâche pour Sara : relancer Atlas »)")
    if prompt:
        send_message(prompt)
    active = [show_exchange(exchange) for exchange in exchanges]
    if (bool(exchanges) and exchanges[-1]["awaiting_reply"]) != awaiting:
        st.rerun()  # une question vient d'arriver : le champ de saisie doit annoncer une réponse
    if exchanges:
        st.session_state.request_id = exchanges[-1]["request_id"]
    if any(active):
        time.sleep(POLL_SECONDS)
        st.rerun()


def decide(approval_id: int, decision: str, edited_args: dict | None, comment: str) -> None:
    """Envoie la décision avec le jeton du profil courant ; l'API vérifie le rôle."""
    body = {"decision": decision, "edited_args": edited_args, "comment": comment or None}
    if api("POST", f"/approvals/{approval_id}/decision", json=body, headers=token_headers()):
        st.rerun()


def show_action(item: dict) -> None:
    """Action en langage clair, demandeur et demande d'origine mot pour mot."""
    if item.get("deletion"):
        st.error(item["action"], icon="🗑️")
    else:
        st.subheader(item["action"])
    st.caption(f"Demandée par **{item.get('requested_by') or 'inconnu'}** — outil `{item['tool']}` — "
               f"étape {item['step_id']} — demande `{item['request_id']}`")
    st.markdown("**Demande d'origine, mot pour mot**")
    st.text(item["raw_message"] or "")


def show_email(email: dict) -> None:
    """Email concerné : destinataire, objet et corps complet."""
    st.markdown(f"**À** : {email.get('to')}  \n**Objet** : {email.get('subject')}")
    st.text(email.get("body", ""))


def show_changes(item: dict) -> None:
    """Modification ou suppression : champs modifiés, puis l'enregistrement avant et après."""
    for change in item.get("changes") or []:
        st.markdown(f"**{change['field']} : {change['before']} → {change['after']}**")
    before, after = st.columns(2)
    before.write("Avant")
    before.json(item["before"] or {})
    after.write("Après")
    if item.get("deletion"):
        after.warning("Enregistrement supprimé")
    else:
        after.json(item["after"] or {})


def show_decision_form(item: dict) -> None:
    """Arguments modifiables, commentaire et les trois décisions (profil validateur seulement)."""
    key = f"approval_{item['id']}"
    raw_args = st.text_area("Arguments (JSON modifiable)", key=f"{key}_args",
                            value=json.dumps(item["args"], ensure_ascii=False, indent=2))
    comment = st.text_input("Commentaire", key=f"{key}_comment")
    approve, edit, reject = st.columns(3)
    if approve.button("Approuver", key=f"{key}_approve", type="primary"):
        decide(item["id"], "approve", None, comment)
    if edit.button("Modifier et approuver", key=f"{key}_edit"):
        try:
            decide(item["id"], "edit", json.loads(raw_args), comment)
        except json.JSONDecodeError as exc:
            st.error(f"JSON invalide : {exc}")
    if reject.button("Refuser", key=f"{key}_reject"):
        decide(item["id"], "reject", None, comment)


def show_own_request(item: dict) -> None:
    """Demande du validateur lui-même : il peut la refuser, un autre validateur doit l'approuver."""
    st.info("Vous êtes l'auteur de cette demande : un autre validateur doit l'approuver. "
            "Vous pouvez seulement la refuser.")
    st.markdown("**Arguments**")
    st.json(item["args"])
    comment = st.text_input("Commentaire", key=f"approval_{item['id']}_comment")
    if st.button("Refuser", key=f"approval_{item['id']}_reject"):
        decide(item["id"], "reject", None, comment)


def show_approval(item: dict) -> None:
    """Affiche une action en attente ; les boutons de décision sont réservés au validateur."""
    with st.container(border=True):
        show_action(item)
        if item["email"]:
            show_email(item["email"])
        if item["before"] or item["after"]:
            show_changes(item)
        if can_decide() and is_own_request(item):
            show_own_request(item)
        elif can_decide():
            show_decision_form(item)
        else:
            st.markdown("**Arguments**")
            st.json(item["args"])


def clear_focus() -> None:
    """Revient à la liste complète des validations."""
    st.session_state.focus_request = None


def focused(items: list[dict]) -> list[dict]:
    """Validations de la demande ouverte depuis la page Assistant, sinon toutes."""
    request_id = st.session_state.get("focus_request")
    selected = [item for item in items if item["request_id"] == request_id]
    if not selected:
        return items
    st.info(f"Validations de la demande `{request_id}`.")
    st.button("Voir toutes les validations", on_click=clear_focus)
    return selected


def page_validations() -> None:
    """Page 2 : actions en attente, avec approuver, modifier, refuser."""
    st.header("Validations")
    if not can_decide():
        st.info(f"Profil « {profile_label(st.session_state.current)} » : lecture seule. Seul un "
                "profil validateur peut approuver, modifier ou refuser.")
    items = api("GET", "/approvals", params={"status": "pending"})
    if items is None:
        return
    st.metric("Validations en attente", len(items))
    if not items:
        st.info("Aucune action en attente de validation.")
    for item in focused(items):
        show_approval(item)


def local_time(ts: str) -> str:
    """Heure locale d'un événement (le journal est horodaté en UTC)."""
    return datetime.fromisoformat(ts).replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")


def duration(ms: int | None) -> str:
    """Durée lisible : millisecondes, ou secondes au-delà d'une seconde."""
    if ms is None:
        return "—"
    return f"{ms} ms" if ms < 1000 else f"{ms / 1000:.1f} s".replace(".", ",")


def event_title(event: dict) -> str:
    """Libellé d'un événement ; un événement de sécurité porte un bouclier."""
    return f"{SHIELD} {event['label']}" if event["security"] else event["label"]


def show_journal_metrics(events: list[dict]) -> None:
    """Chiffres de la demande : appels au modèle, événements de sécurité, durée totale."""
    llm = [e["duration_ms"] for e in events if e["event"] in ("llm_call", "llm_retry")]
    total = sum(e["duration_ms"] or 0 for e in events)
    average, security, calls, spent = st.columns(4)
    if llm:
        average.metric("Durée moyenne des appels au LLM", f"{sum(llm) / len(llm):.0f} ms")
    security.metric("Événements de sécurité", str(len([e for e in events if e["security"]])))
    calls.metric("Appels au modèle", str(len(llm)))
    spent.metric("Durée cumulée", duration(total))


def show_security_events(events: list[dict]) -> None:
    """Événements de sécurité, mis en évidence : approbation, refus, valeur rejetée, étape retirée."""
    for event in (e for e in events if e["security"]):
        line = (f"{local_time(event['ts'])} — **{event['label']}** ({event['actor_label']}) : "
                f"{event['summary']}")
        SECURITY_BOXES[event["security"]](line, icon=SHIELD)


def show_timeline(events: list[dict]) -> None:
    """Chronologie : heure, acteur, événement, détail, durée ; puis le contenu brut de chacun."""
    st.dataframe([{"heure": local_time(e["ts"]), "acteur": e["actor_label"],
                   "événement": event_title(e), "détail": e["summary"],
                   "durée": duration(e["duration_ms"])} for e in events],
                 width="stretch", hide_index=True)
    st.caption("Contenu brut de chaque événement")
    for event in events:
        title = f"{local_time(event['ts'])} — {event['actor_label']} — {event_title(event)}"
        if event["duration_ms"] is not None:
            title += f" — {duration(event['duration_ms'])}"
        with st.expander(title):
            st.json(event["payload"] or {})


def percent(rate: float | None) -> str:
    """Taux lisible ; un tiret quand rien n'a encore été mesuré."""
    return "—" if rate is None else f"{rate * 100:.1f} %".replace(".", ",")


def show_indicators() -> None:
    """Indicateurs sur toutes les demandes, avec les nombres dont chaque taux est tiré."""
    data = api("GET", "/indicators")
    if data is None:
        return
    if not data["requests"]:
        st.info("Aucune demande dans le journal : les indicateurs apparaîtront après la première.")
        return
    llm, asked, human, tools = (data[key] for key in ("llm", "clarification", "approvals", "tools"))
    cards = [
        ("Demandes", str(data["requests"]), "dans le journal"),
        ("Durée moyenne par appel", duration(llm["average_ms"]), f"{llm['calls']} appel(s) au modèle"),
        ("Taux de relance", percent(llm["retry_rate"]),
         f"{llm['retries']} sortie(s) refusée(s) sur {llm['calls']} appel(s)"),
        ("Taux de clarification", percent(asked["rate"]),
         f"{asked['requests']} demande(s) sur {data['requests']}"),
        ("Taux d'approbation", percent(human["approval_rate"]),
         f"{human['approved'] + human['edited']} sur {human['decisions']} décision(s), "
         f"dont {human['edited']} après modification"),
        ("Taux de refus", percent(human["refusal_rate"]),
         f"{human['rejected'] + human['expired']} sur {human['decisions']} décision(s), "
         f"dont {human['expired']} expirée(s)"),
        ("Taux d'échec des outils", percent(tools["failure_rate"]),
         f"{tools['failures']} échec(s) sur {tools['calls']} appel(s)"),
    ]
    for start in range(0, len(cards), 4):
        for column, (label, value, detail) in zip(st.columns(4), cards[start:start + 4]):
            column.metric(label, value)
            column.caption(detail)


def page_journal() -> None:
    """Page 3 : chronologie d'une demande et indicateurs, à partir du journal d'audit.

    La vue est choisie par un bouton radio et non par `st.tabs` : le navigateur oubliait l'onglet choisi
    si l'on cliquait avant la fin du chargement. L'identifiant saisi est réécrit à chaque passage, sinon
    Streamlit l'effacerait pendant que l'autre vue est affichée.
    """
    st.header("Journal")
    default = st.session_state.get("request_id") or ""
    st.session_state.journal_request = st.session_state.get("journal_request", default)
    view = st.radio("Vue du journal", list(JOURNAL_VIEWS), horizontal=True, key="journal_view",
                    label_visibility="collapsed")
    JOURNAL_VIEWS[view]()


def show_request_journal() -> None:
    """Chronologie de la demande choisie."""
    request_id = st.text_input("Identifiant de la demande", key="journal_request")
    if not request_id:
        st.info("Saisissez l'identifiant d'une demande pour afficher sa chronologie.")
        return
    events = api("GET", "/audit", params={"request_id": request_id})
    if events is None:
        return
    if not events:
        st.warning("Aucun événement pour cette demande.")
        return
    show_journal_metrics(events)
    show_security_events(events)
    show_timeline(events)


JOURNAL_VIEWS = {"Une demande": show_request_journal, "Indicateurs": show_indicators}
PAGES = {"Assistant": page_assistant, "Validations": page_validations, "Journal": page_journal}


def keep_page(menu_key: str) -> None:
    """Retient la page que l'utilisateur vient de choisir ; le Journal repartira de la dernière demande."""
    st.session_state.pop("journal_request", None)
    st.session_state.page = st.session_state[menu_key]


def choose_page(count: int) -> str:
    """Menu des pages, avec le nombre de validations en attente.

    Le navigateur renvoie le libellé affiché ; quand le nombre change, l'ancien libellé n'existe
    plus et Streamlit reviendrait à la première page. La page est donc retenue à part, et le menu
    change de clé en même temps que de libellé.
    """
    page, menu_key = st.session_state.setdefault("page", "Assistant"), f"menu_{count}"
    if st.session_state.get(menu_key) != page:
        st.session_state[menu_key] = page
    labels = {name: (f"Validations ({count})" if name == "Validations" and count else name)
              for name in PAGES}
    st.sidebar.radio("Page", list(PAGES), format_func=labels.get, key=menu_key,
                     on_change=keep_page, args=(menu_key,))
    return page


def main() -> None:
    """Point d'entrée : navigation entre les trois pages."""
    st.set_page_config(page_title="Agent d'automatisation", page_icon="🤖", layout="wide")
    st.sidebar.title("Agent d'automatisation")
    st.session_state.current = choose_profile()
    page = choose_page(pending_count())
    show_data_source()
    PAGES[page]()


main()
