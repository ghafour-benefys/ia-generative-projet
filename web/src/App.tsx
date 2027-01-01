import { useCallback, useEffect, useRef, useState } from "react";
import { api, Approval, AuditEvent, capitalize, Detail, Health, Integration, isFinal, Profile } from "./api";
import { Assistant } from "./Assistant";
import { Circuit } from "./Circuit";
import { stations } from "./stations";
import { Demo } from "./Demo";
import { Integrations } from "./Integrations";
import { Journal } from "./Journal";
import { Validations } from "./Validations";

export interface Turn { role: "user" | "agent"; text: string }
export interface Exchange { id: string; turns: Turn[]; sentAt: number }
export type Threads = Record<string, Exchange[]>;
export type Page = "demo" | "assistant" | "validations" | "journal" | "integrations";

const PAGES: [Page, string][] = [["demo", "Démonstration"], ["assistant", "Assistant"], ["validations", "Validations"], ["journal", "Journal"],
  ["integrations", "Intégrations"]];
const POLL_MS = 1500;
const DOMAINS: [string, string[]][] = [["modèle d'IA", ["ollama"]], ["emails", ["gmail", "smtp"]], ["tâches", ["trello"]], ["CRM", ["hubspot"]]];
const NAMES: Record<string, string> = { ollama: "Ollama, sur ce PC", gmail: "Gmail", smtp: "SMTP", trello: "Trello", hubspot: "HubSpot" };

/** Valeur gardée dans le navigateur : un rechargement de la page ne perd ni le fil ni le profil. */
function useStored<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      return JSON.parse(localStorage.getItem(key) ?? "null") ?? initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => localStorage.setItem(key, JSON.stringify(value)), [key, value]);
  return [value, setValue] as const;
}

/** Relance `task` après chaque passage, sans jamais en superposer deux. */
function usePolling(task: () => Promise<void>, delay: number) {
  useEffect(() => {
    let timer = 0;
    let stopped = false;
    const run = async () => {
      await task();
      if (!stopped) timer = window.setTimeout(run, delay);
    };
    void run();
    return () => { stopped = true; clearTimeout(timer); };
  }, [task, delay]);
}

function useClock(running: boolean): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return now;
}

function elapsed(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${String(seconds % 60).padStart(2, "0")} s`;
}

function modelStatus(health: Health | null): [string, string] {
  if (!health) return ["bad", "API injoignable"];
  if (health.db !== "ok") return ["bad", "Base indisponible"];
  if (health.llm === "loading") return ["busy", "Modèle en chargement"];
  return health.llm === "ok" ? ["good", "Modèle prêt"] : ["bad", "Modèle indisponible"];
}

/** Ce qui est réel et ce qui est simulé, domaine par domaine ; un service incomplet refuse toute action. */
function dataSource(items: Integration[]): { text: string; real: boolean } {
  if (!items.length) return { text: "", real: false };
  const used = (keys: string[]) => items.find((item) => keys.includes(item.key) && item.state !== "off");
  const sort = (wanted: boolean) => DOMAINS.filter(([, keys]) => !!used(keys) === wanted);
  const real = sort(true).map(([label, keys]) => {
    const { key, state } = used(keys)!;
    return `${label} (${NAMES[key]}${state === "incomplete" ? ", configuration incomplète" : ""})`;
  });
  const simulated = sort(false).map(([label]) => label);
  return {
    text: [real.length && `Réel : ${real.join(", ")}.`, simulated.length && `Simulé : ${simulated.join(", ")}.`].filter(Boolean).join(" "),
    real: DOMAINS.some(([, keys]) => !keys.includes("ollama") && !!used(keys)),
  };
}

export function App() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useStored("profile", "");
  const [page, setPage] = useStored<Page>("page", "assistant");
  const [threads, setThreads] = useStored<Threads>("threads", {});
  const [selected, setSelected] = useStored<Record<string, string>>("selected", {});
  const [validationId, setValidationId] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, Detail>>({});
  const [audits, setAudits] = useState<Record<string, AuditEvent[]>>({});
  const [pending, setPending] = useState<Approval[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [services, setServices] = useState<Integration[]>([]);
  const [error, setError] = useState("");
  const epoch = useRef(0);

  const profile = profiles.find((item) => item.user_id === profileId) ?? profiles[0];
  const exchanges = profile ? threads[profile.user_id] ?? [] : [];
  const current = exchanges.find((item) => item.id === selected[profile?.user_id]) ?? exchanges.at(-1);
  const shownId = page === "validations" ? validationId ?? pending[0]?.request_id : current?.id;
  const shown = shownId ? details[shownId] : undefined;
  const sentAt = Object.values(threads).flat().find((item) => item.id === shownId)?.sentAt;

  const loadRequest = useCallback(async (id: string) => {
    const started = epoch.current;
    const [detail, events] = await Promise.all([api.request(id), api.audit(id)]);
    if (started !== epoch.current) return; // une réponse vient d'être envoyée : cet état est périmé
    setDetails((all) => ({ ...all, [id]: detail }));
    setAudits((all) => ({ ...all, [id]: events }));
  }, []);

  const watched = [...new Set([...exchanges.map((item) => item.id), ...(shownId ? [shownId] : [])])]
    .filter((id) => !isFinal(details[id])).join(",");
  usePolling(useCallback(async () => {
    await Promise.allSettled(watched.split(",").filter(Boolean).map(loadRequest));
  }, [watched, loadRequest]), POLL_MS);

  const loadPending = useCallback(async () => {
    try { setPending(await api.approvals()); } catch { /* l'état de l'API est affiché en haut */ }
  }, []);
  usePolling(loadPending, POLL_MS);
  usePolling(useCallback(async () => {
    if (!profiles.length) await api.profiles().then(setProfiles, () => undefined);
    await api.health().then(setHealth, () => setHealth(null));
    await api.integrations().then(setServices, () => setServices([]));
  }, [profiles.length]), 4000);

  const running = !!shown && !isFinal(shown);
  const now = useClock(running);
  const clock = running && sentAt ? elapsed(now - sentAt) : "";

  const update = (id: string, change: (item: Exchange) => Exchange) => setThreads((all) => ({
    ...all, [profile!.user_id]: (all[profile!.user_id] ?? []).map((item) => (item.id === id ? change(item) : item)),
  }));

  async function submitAs(author: Profile, text: string) {
    const { request_id: id } = await api.submit(author, text);
    const exchange: Exchange = { id, turns: [{ role: "user", text }], sentAt: Date.now() };
    setThreads((all) => ({ ...all, [author.user_id]: [...(all[author.user_id] ?? []), exchange] }));
    setSelected((all) => ({ ...all, [author.user_id]: id }));
  }

  /** Lance une étape de la démonstration au nom d'un simple utilisateur, puis montre l'assistant. */
  async function launch(text: string) {
    const author = profiles.find((item) => item.role === "utilisateur") ?? profile!;
    setError("");
    try {
      await submitAs(author, text);
      setProfileId(author.user_id);
      setPage("assistant");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  async function send(text: string): Promise<boolean> {
    if (!profile) return false;
    setError("");
    const last = current && details[current.id];
    try {
      if (current && last?.status === "clarifying" && last.question) {
        await api.reply(profile, current.id, text);
        epoch.current += 1;
        const question = last.question;
        setDetails(({ [current.id]: _, ...rest }) => rest);
        update(current.id, (item) => ({
          ...item, sentAt: Date.now(),
          turns: [...item.turns, { role: "agent", text: question }, { role: "user", text }],
        }));
      } else {
        await submitAs(profile, text);
      }
      return true;
    } catch (problem) {
      setError((problem as Error).message);
      return false;
    }
  }

  function openValidation(requestId: string) {
    setValidationId(requestId);
    setPage("validations");
  }

  function goTo(next: Page) {
    if (next === "validations") setValidationId(null);
    setPage(next);
  }

  function clearThread() {
    setThreads((all) => ({ ...all, [profile!.user_id]: [] }));
  }

  const [tone, status] = modelStatus(health);
  const source = dataSource(services);
  return (
    <>
      <header className="top">
        <div className="bar">
          <h1>Agent d'automatisation</h1>
          <nav aria-label="Pages">
            {PAGES.map(([key, label]) => (
              <button key={key} aria-current={page === key ? "page" : undefined} onClick={() => goTo(key)}>
                {label}
                {key === "validations" && pending.length > 0 && <span className="count">{pending.length}</span>}
              </button>
            ))}
          </nav>
          <p className={`model model-${tone}`}><span />{status}</p>
          <div className="profiles" role="group" aria-label="Profil">
            {profiles.map((item) => (
              <button key={item.user_id} aria-pressed={item === profile} onClick={() => setProfileId(item.user_id)}>
                <strong>{capitalize(item.user_id)}</strong> {item.role ?? "sans jeton"}
              </button>
            ))}
          </div>
        </div>
        {(page === "assistant" || page === "validations") && (
          <Circuit path={stations(shown, shownId ? audits[shownId] ?? [] : [])} clock={clock}
            title={shown?.raw_message ?? "Chaque demande suit ce parcours. Une action sensible s'arrête à la barrière."} />
        )}
      </header>
      <main>
        <p className={source.real ? "source source-real" : "source"}>{source.text}</p>
        {error && <p className="alert" role="alert">{error}<button onClick={() => setError("")}>Fermer</button></p>}
        {profile && page === "assistant" && (
          <Assistant key={profile.user_id} exchanges={exchanges} current={current} details={details} clock={clock}
            loading={health?.llm === "loading"} onSend={send} onClear={clearThread} onValidate={openValidation}
            onSelect={(id) => setSelected((all) => ({ ...all, [profile.user_id]: id }))} />
        )}
        {profile && page === "validations" && (
          <Validations profile={profile} profiles={profiles} items={pending} shownId={shownId} shown={shown}
            onProfile={setProfileId} onShow={setValidationId}
            onDecided={async (requestId) => {
              setValidationId(requestId);
              await Promise.allSettled([loadPending(), loadRequest(requestId)]);
            }} />
        )}
        {page === "journal" && <Journal threads={threads} initial={current?.id ?? ""} />}
        {profile && page === "demo" && (
          <Demo exchanges={Object.values(threads).flat()} details={details} services={services}
            ready={health?.llm === "ok"} onLaunch={launch} onPage={goTo} />
        )}
        {profile && page === "integrations" && <Integrations profile={profile} />}
      </main>
    </>
  );
}
