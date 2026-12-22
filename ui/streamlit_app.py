"""Interface Streamlit : Assistant, Validations, Journal."""
from __future__ import annotations

import json
import os
import time

import httpx
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
VALIDATOR_TOKEN = os.environ.get("VALIDATOR_TOKEN", "")
POLL_SECONDS = 2
ACTIVE_STATUSES = {"received", "planned", "running"}
STEP_ICONS = {"pending": "⏳", "approved": "✅", "done": "✔️", "rejected": "⛔", "failed": "❌"}
STATUS_LABELS = {
    "received": "reçue", "clarifying": "question en attente", "planned": "planifiée",
    "awaiting_approval": "en attente de validation", "running": "en cours",
    "done": "terminée", "rejected": "refusée", "failed": "en échec",
}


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


def show_plan(detail: dict) -> None:
    """Affiche l'intention détectée, le plan et l'avancement étape par étape."""
    intent, plan = detail.get("intent"), detail.get("plan")
    if intent:
        st.caption(f"Intention : **{intent['intent']}** (confiance {intent['confidence']:.0%})")
        entities = {k: v for k, v in intent["entities"].items() if v}
        if entities:
            st.json(entities, expanded=False)
    if plan and plan["steps"]:
        st.caption(f"Plan : {plan['summary']}")
        for step in plan["steps"]:
            icon = STEP_ICONS.get(step["status"], "•")
            st.write(f"{icon} Étape {step['id']} — `{step['tool']}` — risque {step['risk']} — {step['status']}")
            if step["result"]:
                st.json(step["result"], expanded=False)


def send_message(text: str) -> None:
    """Soumet une nouvelle demande, ou répond à la question en attente."""
    state = st.session_state
    state.messages.append({"role": "user", "content": text})
    if state.get("awaiting_reply") and state.get("request_id"):
        result = api("POST", f"/requests/{state.request_id}/reply", json={"message": text})
    else:
        result = api("POST", "/requests", json={"message": text, "channel": "chat",
                                                "user_id": state.user_id})
    if result:
        state.request_id, state.awaiting_reply, state.reported = result["request_id"], False, None


def report_progress(detail: dict) -> None:
    """Ajoute au fil la question ou la réponse dès qu'elle est disponible."""
    state = st.session_state
    status = detail["status"]
    text = None
    if status == "clarifying" and detail["question"]:
        text, state.awaiting_reply = detail["question"], True
    elif status == "awaiting_approval":
        text = "Une action sensible attend une validation humaine (page « Validations »)."
    elif status in ("done", "rejected", "failed"):
        text = detail["answer"] or f"Demande {STATUS_LABELS[status]}."
    marker = (detail["request_id"], status, text)
    if text and state.get("reported") != marker:
        state.messages.append({"role": "assistant", "content": text})
        state.reported = marker


def page_assistant() -> None:
    """Page 1 : chat, intention, plan et avancement."""
    st.header("Assistant")
    state = st.session_state
    state.setdefault("messages", [])
    state.user_id = st.sidebar.text_input("Identifiant utilisateur", value=state.get("user_id", "demo"))
    resumed = st.sidebar.text_input("Reprendre une demande (identifiant)", key="resume_id")
    if resumed and resumed != state.get("request_id"):
        state.request_id, state.awaiting_reply, state.reported = resumed.strip(), False, None
    prompt = st.chat_input("Votre demande (ex. « Crée une tâche pour Sara : relancer Atlas »)")
    if prompt:
        send_message(prompt)
    detail = api("GET", f"/requests/{state.request_id}") if state.get("request_id") else None
    if detail:
        report_progress(detail)
    for message in state.messages:
        st.chat_message(message["role"]).write(message["content"])
    if not detail:
        return
    st.divider()
    st.caption(f"Demande `{detail['request_id']}` — statut : **{STATUS_LABELS.get(detail['status'], detail['status'])}**")
    show_plan(detail)
    if detail["status"] in ACTIVE_STATUSES or detail["status"] == "awaiting_approval":
        time.sleep(POLL_SECONDS)
        st.rerun()


def decide(approval_id: int, decision: str, edited_args: dict | None, comment: str) -> None:
    """Envoie la décision du validateur."""
    body = {"decision": decision, "edited_args": edited_args, "comment": comment or None}
    headers = {"X-User-Token": st.session_state.get("validator_token", "")}
    if api("POST", f"/approvals/{approval_id}/decision", json=body, headers=headers):
        st.rerun()


def show_approval(item: dict) -> None:
    """Affiche une action en attente avec ses boutons de décision."""
    with st.container(border=True):
        if item.get("deletion"):
            st.error(item["action"], icon="🗑️")
        else:
            st.subheader(item["action"])
        st.write(f"Demande d'origine : « {item['raw_message']} »")
        st.caption(f"Outil `{item['tool']}` — étape {item['step_id']} — demande `{item['request_id']}`")
        if item["email"]:
            st.write(f"**À** : {item['email'].get('to')}  \n**Objet** : {item['email'].get('subject')}")
            st.text(item["email"].get("body", ""))
        if item["before"] or item["after"]:
            before, after = st.columns(2)
            before.write("Avant")
            before.json(item["before"] or {})
            after.write("Après")
            after.json(item["after"] or {})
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


def page_validations() -> None:
    """Page 2 : actions en attente, avec approuver, modifier, refuser."""
    st.header("Validations")
    st.sidebar.text_input("Jeton du validateur", value=VALIDATOR_TOKEN, type="password",
                          key="validator_token", help="Seul le rôle « validateur » peut décider.")
    items = api("GET", "/approvals", params={"status": "pending"})
    if items is None:
        return
    st.metric("Validations en attente", len(items))
    if not items:
        st.info("Aucune action en attente de validation.")
    for item in items:
        show_approval(item)


def page_journal() -> None:
    """Page 3 : chronologie d'une demande à partir du journal d'audit."""
    st.header("Journal")
    default = st.session_state.get("request_id") or ""
    request_id = st.text_input("Identifiant de la demande", value=default)
    if not request_id:
        st.info("Saisissez l'identifiant d'une demande pour afficher sa chronologie.")
        return
    events = api("GET", "/audit", params={"request_id": request_id})
    if events is None:
        return
    if not events:
        st.warning("Aucun événement pour cette demande.")
        return
    llm_durations = [e["duration_ms"] for e in events if e["event"] in ("llm_call", "llm_retry")]
    if llm_durations:
        st.metric("Durée moyenne des appels au LLM", f"{sum(llm_durations) / len(llm_durations):.0f} ms")
    st.dataframe([{"heure": e["ts"], "acteur": e["actor"], "événement": e["event"],
                   "durée (ms)": e["duration_ms"]} for e in events], width="stretch")
    for event in events:
        with st.expander(f"{event['ts']} — {event['actor']} — {event['event']}"):
            st.json(event["payload"] or {})


PAGES = {"Assistant": page_assistant, "Validations": page_validations, "Journal": page_journal}


def main() -> None:
    """Point d'entrée : navigation entre les trois pages."""
    st.set_page_config(page_title="Agent d'automatisation", page_icon="🤖", layout="wide")
    st.sidebar.title("Agent d'automatisation")
    count = pending_count()
    labels = {name: (f"Validations ({count})" if name == "Validations" and count else name)
              for name in PAGES}
    choice = st.sidebar.radio("Page", list(PAGES), format_func=labels.get, key="page")
    PAGES[choice]()


main()
