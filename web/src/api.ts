/** Types et appels de l'API, à travers le relais `/api` de `web/server.py`. */

export type Json = Record<string, unknown>;
export interface Profile { user_id: string; role: "utilisateur" | "validateur" | null }
export interface Decision { status: string; decided_by: string | null; comment: string | null }
export interface StepView {
  id: number | null; tool: string; action: string; risk: "faible" | "moyen" | "eleve" | null;
  state: string; detail: string | null; reason: string | null; approval: Decision | null;
}
export interface Intent {
  intent: string; confidence: number; entities: Json; missing_fields: string[];
}
export interface Display {
  intent: Intent | null; steps: StepView[]; notices: { kind: string; text: string }[];
  waiting: { approval_id: number; step_id: number; text: string }[];
  progress: { current: string; stages: { key: string; label: string; state: string }[] } | null;
  answer: string | null;
}
export interface Detail {
  request_id: string; status: string; question: string | null; raw_message: string; user_id: string;
  plan: { summary?: string; steps: { id: number; result: Json | null }[] } | null;
  results: { step_id: number; tool: string; status: string; result: Json | null }[];
  display: Display;
}
export interface Approval {
  id: number; request_id: string; step_id: number; tool: string; args: Json; status: string;
  action: string; deletion: boolean; raw_message: string | null; requested_by: string | null;
  role_separation: boolean; email: { to?: string; subject?: string; body?: string } | null;
  external_recipient: boolean; before: Json | null; after: Json | null;
  changes: { field: string; before: unknown; after: unknown }[]; decided_by: string | null;
}
export interface AuditEvent {
  id: number; ts: string; actor: string; event: string; payload: Json | null; duration_ms: number | null;
  label: string; actor_label: string; security: string | null; summary: string;
}
export interface Health {
  api: string; db: string; llm: string; connectors?: Record<string, { mode: string; state: string }>;
}
export interface Integration { key: string; state: "off" | "incomplete" | "configured"; missing: string[] }
export interface Indicators {
  requests: number;
  llm: { calls: number; average_ms: number | null; retries: number; retry_rate: number | null };
  clarification: { requests: number; rate: number | null };
  approvals: {
    decisions: number; approved: number; edited: number; rejected: number; expired: number;
    approval_rate: number | null; refusal_rate: number | null;
  };
  tools: { calls: number; failures: number; failure_rate: number | null };
  details: {
    agents: { agent: string; calls: number; min_ms: number; q1_ms: number; median_ms: number; q3_ms: number; max_ms: number }[];
    tools: { tool: string; calls: number; failures: number }[];
    days: { day: string; requests: number }[];
  };
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("Interface déconnectée : le serveur web ne répond pas.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `Erreur de l'API (${response.status})`);
  }
  return body as T;
}

const post = <T,>(path: string, profile: Profile, body: unknown) =>
  call<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Profile": profile.user_id },
    body: JSON.stringify(body),
  });

export const api = {
  profiles: () => call<Profile[]>("/profiles"),
  health: () => call<Health>("/health"),
  request: (id: string) => call<Detail>(`/requests/${encodeURIComponent(id)}`),
  audit: (id: string) => call<AuditEvent[]>(`/audit?request_id=${encodeURIComponent(id)}`),
  approvals: () => call<Approval[]>("/approvals?status=pending"),
  indicators: () => call<Indicators>("/indicators"),
  integrations: () => call<Integration[]>("/integrations"),
  testIntegration: (profile: Profile, key: string) =>
    post<{ ok: boolean; message: string }>(`/integrations/${key}/test`, profile, {}),
  submit: (profile: Profile, message: string) =>
    post<{ request_id: string }>("/requests", profile, { message, channel: "chat", user_id: profile.user_id }),
  reply: (profile: Profile, id: string, message: string) =>
    post<unknown>(`/requests/${encodeURIComponent(id)}/reply`, profile, { message }),
  decide: (profile: Profile, id: number, decision: "approve" | "edit" | "reject", edited_args: Json | null, comment: string) =>
    post<Approval>(`/approvals/${id}/decision`, profile, { decision, edited_args, comment: comment || null }),
};

export const FINAL = ["done", "rejected", "failed"];
export const isFinal = (detail?: Detail) => !!detail && FINAL.includes(detail.status);
export const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Durée lisible : « 450 ms », « 12,3 s », « 2 min 05 s ». */
export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
  return `${Math.floor(ms / 60000)} min ${String(Math.floor(ms / 1000) % 60).padStart(2, "0")} s`;
}
