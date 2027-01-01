/** Position d'une demande dans le graphe, déduite de ce que l'API a enregistré. */
import { AuditEvent, capitalize, Detail, duration, isFinal, StepView } from "./api";

export type StationState = "idle" | "active" | "ask" | "wait" | "done" | "refused" | "failed" | "skipped" | "open";
export interface Station { key: string; label: string; state: StationState; note: string }

const LABELS = { analyse: "Analyse", plan: "Plan", validation: "Validation", execution: "Exécution", reponse: "Réponse" };
const IDLE = {
  analyse: "comprend la demande", plan: "prépare les actions", validation: "un humain décide",
  execution: "lance les outils", reponse: "rend compte",
};
type Key = keyof typeof LABELS;
const KEYS = Object.keys(LABELS) as Key[];
const ACTORS: Record<string, Key> = {
  router: "analyse", clarifier: "analyse", planner: "plan", summarizer: "reponse",
};

/** Temps passé à chaque station, d'après le journal. */
function spent(events: AuditEvent[]): Partial<Record<Key, number>> {
  const total: Partial<Record<Key, number>> = {};
  for (const event of events) {
    const key = ACTORS[event.actor] ?? (/^tool:|_agent$/.test(event.actor) ? "execution" : undefined);
    if (key && event.duration_ms) total[key] = (total[key] ?? 0) + event.duration_ms;
  }
  return total;
}

/** État de la barrière : ce qu'un validateur a décidé, doit décider, ou n'a pas à décider. */
function gate(detail: Detail, steps: StepView[]): [StationState, string] {
  if (detail.display.waiting.length) return ["wait", "attend un validateur"];
  const decided = steps.filter((step) => step.approval).map((step) => step.approval!);
  if (decided.some((item) => item.status === "expired")) return ["refused", "délai dépassé"];
  const by = (name: string | null) => (name ? ` par ${capitalize(name)}` : "");
  const refused = decided.find((item) => item.status === "rejected");
  if (refused) return ["refused", `refusée${by(refused.decided_by)}`];
  if (decided.length) {
    const edited = decided.some((item) => item.status === "edited");
    return ["done", `${edited ? "modifiée" : "approuvée"}${by(decided[0].decided_by)}`];
  }
  if (steps.length && !steps.some((step) => step.risk === "eleve")) return ["open", "pas nécessaire"];
  return isFinal(detail) ? ["skipped", "non atteinte"] : ["idle", "à venir"];
}

/** Stations d'une demande finie : où elle est allée, où elle s'est arrêtée. */
function finished(detail: Detail, steps: StepView[]): Record<Key, [StationState, string]> {
  const failed = detail.status === "failed";
  const ran = steps.some((step) => step.state === "faite");
  const broken: Key | null = !failed ? null : !detail.display.intent ? "analyse" : !steps.length ? "plan" : "execution";
  return {
    analyse: broken === "analyse" ? ["failed", "en échec"] : ["done", "faite"],
    plan: broken === "plan" ? ["failed", "en échec"] : steps.length ? ["done", "prêt"] : ["skipped", "aucune action"],
    validation: gate(detail, steps),
    execution: broken === "execution" ? ["failed", "en échec"] : ran ? ["done", "faite"] : ["skipped", "rien exécuté"],
    reponse: ["done", "donnée"],
  };
}

/** Stations d'une demande en route, en attente d'une réponse ou d'un validateur. */
function moving(detail: Detail, steps: StepView[]): Record<Key, [StationState, string]> {
  const { progress, waiting } = detail.display;
  const state = (key: Key): [StationState, string] => {
    if (key === "validation") return gate(detail, steps);
    if (detail.status === "clarifying") return key === "analyse" ? ["ask", "attend votre réponse"] : ["idle", "à venir"];
    if (waiting.length) return key === "analyse" || key === "plan" ? ["done", "fait"] : ["idle", "à venir"];
    const stage = progress?.stages.find((item) => item.key === key);
    if (stage?.state === "fait") return ["done", "fait"];
    if (stage?.state !== "en cours") return ["idle", "à venir"];
    return ["active", progress!.current === stage.label ? "en cours" : "prépare une question"];
  };
  return Object.fromEntries(KEYS.map((key) => [key, state(key)])) as Record<Key, [StationState, string]>;
}

export function stations(detail: Detail | undefined, events: AuditEvent[]): Station[] {
  if (!detail) return KEYS.map((key) => ({ key, label: LABELS[key], state: "idle", note: IDLE[key] }));
  const steps = detail.display.steps.filter((step) => step.id !== null);
  const states = isFinal(detail) ? finished(detail, steps) : moving(detail, steps);
  const times = spent(events);
  return KEYS.map((key) => {
    const [state, note] = states[key];
    const timed = state === "done" && key !== "validation" && times[key];
    return { key, label: LABELS[key], state, note: timed ? duration(times[key]) : note };
  });
}
