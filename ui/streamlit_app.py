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
FINAL_STATUSES = {"done", "rejected", "failed"}
STATUS_LABELS = {
    "received": "reçue", "clarifying": "question en attente", "planned": "planifiée",
    "awaiting_approval": "en attente de validation", "running": "en cours",
    "done": "terminée", "rejected": "refusée", "failed": "en échec",
}
SIMULATION = ("Démonstration — les emails et les applications métier (CRM, tâches, rapports) sont "
              "simulés : aucun email ne quitte cette machine.")
RISKS = {"faible": ":green-background[risque faible]", "moyen": ":orange-background[risque moyen]",
         "eleve": ":red-background[risque élevé]"}
STATE_ICONS = {"en attente": "⏳", "en attente de validation": "✋", "approuvée": "✅",
               "faite": "✔️", "refusée": "⛔", "retirée": "🚫", "en échec": "❌"}
STAGE_ICONS = {"fait": "✔️", "en cours": "⏳", "à venir": "▫️"}
DECISIONS = {"approved": "approuvée", "edited": "modifiée puis approuvée", "rejected": "refusée",
             "expired": "expirée"}
REASONING = "Raisonnement de l'agent"
WAIT_HINT = "Le modèle tourne sur cette machine : comptez de quelques secondes à une minute."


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


def new_exchange(request_id: str, message: str | None) -> dict:
    """Un échange du fil : une demande, ses questions et réponses, son dernier état connu."""
    turns = [{"role": "user", "content": message}] if message else []
    return {"request_id": request_id, "turns": turns, "awaiting_reply": False,
            "sent_at": time.time() if message else None, "detail": None}


def send_message(text: str) -> None:
    """Répond à la question en attente du dernier échange, sinon soumet une nouvelle demande."""
    state = st.session_state
    last = state.exchanges[-1] if state.exchanges else None
    if last and last["awaiting_reply"]:
        if api("POST", f"/requests/{last['request_id']}/reply", json={"message": text}):
            last["turns"].append({"role": "user", "content": text})
            last["awaiting_reply"], last["sent_at"] = False, time.time()
        return
    result = api("POST", "/requests", json={"message": text, "channel": "chat",
                                            "user_id": state.user_id})
    if result:
        state.exchanges.append(new_exchange(result["request_id"], text))


def resume_exchange(request_id: str) -> None:
    """Ajoute au fil une demande existante, désignée par son identifiant."""
    exchanges = st.session_state.exchanges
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
    """Indicateur de progression : étape en cours, étapes faites, temps écoulé."""
    elapsed = f" ({int(time.time() - sent_at)} s)" if sent_at else ""
    with st.status(f"{progress['current']}…{elapsed}", state="running", expanded=True):
        for stage in progress["stages"]:
            st.markdown(f"{STAGE_ICONS[stage['state']]} {stage['label']}")
        st.caption(WAIT_HINT)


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


def step_line(step: dict) -> str:
    """Une étape du plan : numéro, action, outil, risque en couleur, état, décision et raison."""
    number = f"**{step['id']}.**" if step["id"] is not None else "**—**"
    risk = f" — {RISKS[step['risk']]}" if step["risk"] in RISKS else ""
    approval = step["approval"]
    decided = (f" ({DECISIONS.get(approval['status'], approval['status'])} par "
               f"{approval['decided_by']})") if approval else ""
    reason = f"  \n↳ {step['detail']}" if step["detail"] and step["state"] != "faite" else ""
    return (f"{number} {STATE_ICONS.get(step['state'], '•')} {step['action']} — outil `{step['tool']}`"
            f"{risk} — **{step['state']}**{decided}{reason}")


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
    state = st.session_state
    state.setdefault("exchanges", [])
    state.user_id = st.sidebar.text_input("Identifiant utilisateur", value=state.get("user_id", "demo"))
    resume_exchange(st.sidebar.text_input("Reprendre une demande (identifiant)", key="resume_id").strip())
    awaiting = bool(state.exchanges) and state.exchanges[-1]["awaiting_reply"]
    prompt = st.chat_input("Votre réponse à la question" if awaiting else
                           "Votre demande (ex. « Crée une tâche pour Sara : relancer Atlas »)")
    if prompt:
        send_message(prompt)
    active = [show_exchange(exchange) for exchange in state.exchanges]
    if state.exchanges:
        state.request_id = state.exchanges[-1]["request_id"]
    if any(active):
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
    st.sidebar.text_input("Jeton du validateur", value=VALIDATOR_TOKEN, type="password",
                          key="validator_token", help="Seul le rôle « validateur » peut décider.")
    items = api("GET", "/approvals", params={"status": "pending"})
    if items is None:
        return
    st.metric("Validations en attente", len(items))
    if not items:
        st.info("Aucune action en attente de validation.")
    for item in focused(items):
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
    st.caption(SIMULATION)
    PAGES[choice]()


main()
