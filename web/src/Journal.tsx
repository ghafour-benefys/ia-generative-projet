import { useEffect, useState } from "react";
import { api, AuditEvent, capitalize, duration } from "./api";
import type { Threads } from "./App";
import { IndicatorsView } from "./Indicators";

const time = (ts: string) => new Date(/[Z+]/.test(ts.slice(10)) ? ts : `${ts}Z`).toLocaleTimeString("fr-FR");
const REFUSALS = ["refus"];
const tone = (event: AuditEvent) => (!event.security ? "" : event.security === "approbation" ? "good" : REFUSALS.includes(event.security) ? "bad" : "warn");

/** Cellule CSV ; une apostrophe empêche un tableur d'y exécuter une formule. */
function cell(value: unknown): string {
  const raw = value === null || value === undefined ? "" : String(value);
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return /[";\n\r]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

function csv(events: AuditEvent[]): string {
  const head = ["id", "horodatage_utc", "acteur", "événement", "sécurité", "détail", "durée_ms", "contenu"];
  const rows = events.map((e) => [e.id, e.ts, e.actor, e.event, e.security, e.summary, e.duration_ms, JSON.stringify(e.payload)]);
  return "\ufeff" + [head, ...rows].map((row) => row.map(cell).join(";")).join("\n") + "\n";
}

function download(name: string, type: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Timeline({ events, id }: { events: AuditEvent[]; id: string }) {
  const [actor, setActor] = useState("");
  const [kind, setKind] = useState("");
  const [security, setSecurity] = useState(false);
  const llm = events.filter((event) => ["llm_call", "llm_retry"].includes(event.event));
  const total = events.reduce((sum, event) => sum + (event.duration_ms ?? 0), 0);
  const kept = events.filter((e) => (!actor || e.actor_label === actor) && (!kind || e.label === kind) && (!security || e.security));
  const choices = (values: string[]) => [...new Set(values)].map((value) => <option key={value}>{value}</option>);
  return (
    <>
      <p className="facts">
        <span><strong>{llm.length}</strong> appel(s) au modèle</span>
        <span><strong>{duration(total)}</strong> de traitement</span>
        <span><strong>{events.filter((event) => event.security).length}</strong> événement(s) de sécurité</span>
      </p>
      <div className="filters">
        <label>Acteur<select value={actor} onChange={(e) => setActor(e.target.value)}><option value="">Tous</option>{choices(events.map((e) => e.actor_label))}</select></label>
        <label>Événement<select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">Tous</option>{choices(events.map((e) => e.label))}</select></label>
        <label className="toggle"><input type="checkbox" checked={security} onChange={(e) => setSecurity(e.target.checked)} /> Sécurité seulement</label>
        <button className="button" onClick={() => download(`journal_${id}.json`, "application/json", JSON.stringify(events, null, 2))}>Tout exporter (JSON)</button>
        <button className="button" onClick={() => download(`journal_${id}.csv`, "text/csv", csv(events))}>Tout exporter (CSV)</button>
      </div>
      {!kept.length && <p className="empty">Aucun événement ne correspond à ces filtres.</p>}
      <ol className="timeline">
        {kept.map((event) => (
          <li key={event.id} className={tone(event)}>
            <details>
              <summary>
                <time>{time(event.ts)}</time>
                <span className="actor">{event.actor_label}</span>
                <span className="what"><strong>{event.label}</strong> {event.summary}</span>
                <span className="ms">{event.duration_ms === null ? "" : duration(event.duration_ms)}</span>
              </summary>
              <pre>{JSON.stringify(event.payload ?? {}, null, 2)}</pre>
            </details>
          </li>
        ))}
      </ol>
    </>
  );
}

function RequestJournal({ threads, initial }: { threads: Threads; initial: string }) {
  const [id, setId] = useState(initial);
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [error, setError] = useState("");
  const known = Object.entries(threads).flatMap(([user, items]) => items.map((item) => ({ user, ...item })))
    .sort((a, b) => b.sentAt - a.sentAt);

  useEffect(() => {
    let stale = false;
    setEvents(null);
    setError("");
    if (!id.trim()) return;
    api.audit(id.trim()).then((found) => { if (!stale) setEvents(found); }, (reason: Error) => { if (!stale) setError(reason.message); });
    return () => { stale = true; };
  }, [id]);

  return (
    <>
      <div className="filters">
        <label className="grow">Demande
          <select value={known.some((item) => item.id === id) ? id : ""} onChange={(event) => setId(event.target.value)}>
            <option value="">Choisir une demande</option>
            {known.map((item) => <option key={item.id} value={item.id}>{capitalize(item.user)} : {item.turns[0].text}</option>)}
          </select>
        </label>
        <label className="grow">Identifiant<input value={id} onChange={(event) => setId(event.target.value)} spellCheck={false} /></label>
      </div>
      {error && <p className="alert" role="alert">{error}</p>}
      {!id && <p className="empty">Choisissez une demande pour afficher sa chronologie.</p>}
      {events?.length === 0 && <p className="empty">Aucun événement pour cette demande.</p>}
      {!!events?.length && <Timeline key={id} events={events} id={id.trim()} />}
    </>
  );
}

export function Journal({ threads, initial }: { threads: Threads; initial: string }) {
  const [view, setView] = useState<"request" | "indicators">("request");
  return (
    <div className="journal">
      <div className="views" role="group" aria-label="Vue du journal">
        <button aria-pressed={view === "request"} onClick={() => setView("request")}>Une demande</button>
        <button aria-pressed={view === "indicators"} onClick={() => setView("indicators")}>Indicateurs</button>
      </div>
      {view === "request" ? <RequestJournal threads={threads} initial={initial} /> : <IndicatorsView />}
    </div>
  );
}
