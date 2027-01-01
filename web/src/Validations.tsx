import { useState } from "react";
import { api, Approval, capitalize, Detail, isFinal, Json, Profile } from "./api";

const LABELS: Record<string, string> = {
  name: "Nom", email: "Email", company: "Société", status: "Statut", title: "Titre", assignee: "Responsable",
  due_date: "Échéance", description: "Description", to: "Destinataire", subject: "Objet", body: "Corps du message",
};
const STATUSES: Record<string, string[]> = {
  "crm.update": ["actif", "inactif", "prospect"], "tasks.update": ["a_faire", "en_cours", "termine"],
};
const RECORD_IDS = ["record_id", "task_id"];
type Fields = Record<string, string>;
const text = (value: unknown) => (value === null || value === undefined ? "" : String(value));
const isGuided = (item: Approval) => item.tool === "email.draft" || (item.tool in STATUSES && !!item.after && Object.keys(item.after).length > 0);

function currentFields(item: Approval): Fields {
  return Object.fromEntries(Object.entries(item.before ?? {})
    .filter(([name]) => !RECORD_IDS.includes(name)).map(([name, value]) => [name, text(value)]));
}

/** Valeurs proposées : l'enregistrement actuel, recouvert par les champs demandés. */
function proposedFields(item: Approval): Fields {
  const source = item.tool === "email.draft" ? item.args : item.after ?? {};
  const asked = Object.fromEntries(Object.entries(source).map(([name, value]) => [name, text(value)]));
  return item.tool === "email.draft" ? asked : { ...currentFields(item), ...asked };
}

/** Arguments à envoyer ; seuls les champs qui diffèrent de l'enregistrement actuel sont transmis. */
function editedArgs(item: Approval, fields: Fields): { args: Json; error?: string } {
  if (item.tool === "email.draft") return { args: { ...item.args, ...fields } };
  const before = currentFields(item);
  const changed = Object.fromEntries(Object.entries(fields).filter(([name, value]) => value !== (before[name] ?? "")));
  if (!Object.keys(changed).length) return { args: item.args, error: "Plus aucun champ n'est modifié : utilisez « Refuser »." };
  if (changed.due_date === "") return { args: item.args, error: "Une échéance ne peut pas être effacée : choisissez une date." };
  return { args: { ...item.args, fields: changed } };
}

function parseArgs(item: Approval, raw: string): { args: Json; error?: string } {
  try {
    const args = JSON.parse(raw);
    if (args && typeof args === "object" && !Array.isArray(args)) return { args };
  } catch { /* même message pour un JSON illisible */ }
  return { args: item.args, error: "JSON invalide : vérifiez les guillemets, les virgules et les accolades." };
}

function Field({ tool, name, value, onChange }: { tool: string; name: string; value: string; onChange: (value: string) => void }) {
  const change = (event: { target: { value: string } }) => onChange(event.target.value);
  const options = name === "status" && STATUSES[tool];
  return (
    <label className={name === "body" || name === "description" ? "field wide" : "field"}>
      {LABELS[name] ?? name}
      {options ? <select value={value} onChange={change}>{[...new Set([value, ...options])].map((item) => <option key={item}>{item}</option>)}</select>
        : name === "body" || name === "description" ? <textarea rows={name === "body" ? 9 : 3} value={value} onChange={change} />
          : <input type={name === "due_date" ? "date" : "text"} value={value} onChange={change} />}
    </label>
  );
}

function EmailPreview({ item }: { item: Approval }) {
  const email = item.email!;
  return (
    <article className="letter">
      {item.external_recipient && (
        <p className="external">{text(email.to).includes("@") ? "Destinataire externe : hors du domaine interne." : "Destinataire pas encore connu : traité comme externe."}</p>
      )}
      <dl><div><dt>À</dt><dd>{email.to || "—"}</dd></div><div><dt>Objet</dt><dd>{email.subject || "—"}</dd></div></dl>
      <p className="letter-body">{email.body}</p>
    </article>
  );
}

function Changes({ item }: { item: Approval }) {
  const record = Object.entries(item.before ?? {});
  return (
    <>
      {item.changes.map((change) => (
        <p className="change" key={change.field}>
          <span>{capitalize(change.field)}</span><del>{text(change.before) || "vide"}</del><ins>{text(change.after) || "vide"}</ins>
        </p>
      ))}
      {record.length > 0 && (
        <details open={item.deletion}>
          <summary>{item.deletion ? "Enregistrement qui sera supprimé" : "Enregistrement complet, avant modification"}</summary>
          <dl>{record.map(([name, value]) => <div key={name}><dt>{LABELS[name] ?? name}</dt><dd>{text(value) || "—"}</dd></div>)}</dl>
        </details>
      )}
    </>
  );
}

interface FormProps { item: Approval; profile: Profile; onDecided: (requestId: string) => Promise<void> }

/** Les trois décisions. « Approuver » envoie la demande d'origine : il se désactive dès qu'un champ change. */
function DecisionForm({ item, profile, onDecided }: FormProps) {
  const proposed = proposedFields(item);
  const original = JSON.stringify(item.args, null, 2);
  const [editing, setEditing] = useState(false);
  const [asJson, setAsJson] = useState(!isGuided(item));
  const [fields, setFields] = useState(proposed);
  const [raw, setRaw] = useState(original);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const own = item.role_separation && item.requested_by?.trim().toLowerCase() === profile.user_id.toLowerCase();
  const touched = editing && (asJson ? raw !== original : Object.entries(fields).some(([name, value]) => value !== proposed[name]));

  async function decide(decision: "approve" | "edit" | "reject") {
    const edited = asJson ? parseArgs(item, raw) : editedArgs(item, fields);
    if (decision === "edit" && edited.error) return setProblem(edited.error);
    setBusy(true);
    setProblem("");
    try {
      await api.decide(profile, item.id, decision, decision === "edit" ? edited.args : null, comment);
      await onDecided(item.request_id);
    } catch (reason) {
      setProblem((reason as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="decision">
      {own && <p className="note">Vous êtes l'auteur de cette demande : un autre validateur doit l'approuver. Vous pouvez seulement la refuser.</p>}
      {editing && !own && (
        <div className="edit">
          {isGuided(item) && <label className="toggle"><input type="checkbox" checked={asJson} onChange={(event) => setAsJson(event.target.checked)} /> Modifier en JSON</label>}
          {asJson
            ? <label className="field wide">Arguments<textarea rows={6} value={raw} spellCheck={false} className="code" onChange={(event) => setRaw(event.target.value)} /></label>
            : Object.entries(fields).map(([name, value]) => (
              <Field key={name} tool={item.tool} name={name} value={value} onChange={(next) => setFields({ ...fields, [name]: next })} />
            ))}
        </div>
      )}
      <label className="field wide">Commentaire (facultatif)
        <input value={comment} onChange={(event) => setComment(event.target.value)} placeholder="Par exemple le motif d'un refus" />
      </label>
      {problem && <p className="alert" role="alert">{problem}</p>}
      <div className="choices">
        {!own && <button className="button approve" disabled={busy || touched} onClick={() => decide("approve")}>Approuver</button>}
        <button className="button refuse" disabled={busy} onClick={() => decide("reject")}>Refuser</button>
        {!own && (editing
          ? <button className="button" disabled={busy || !touched} onClick={() => decide("edit")}>Modifier et approuver</button>
          : <button className="button" disabled={busy} onClick={() => setEditing(true)}>Modifier</button>)}
      </div>
      {touched && <p className="hint">« Modifier et approuver » enverra votre version.</p>}
    </div>
  );
}

/** Ce que devient la demande une fois la décision prise. */
function Outcome({ detail }: { detail: Detail }) {
  const decision = detail.display.steps.map((step) => step.approval).filter(Boolean).at(-1);
  const verb = { approved: "approuvée", edited: "modifiée puis approuvée", rejected: "refusée", expired: "expirée" }[decision?.status ?? ""] ?? "traitée";
  return (
    <section className={`outcome outcome-${detail.status}`} role="status">
      <h2>Action {verb}{decision?.decided_by && ` par ${capitalize(decision.decided_by)}`}</h2>
      {isFinal(detail) ? (detail.display.answer ?? "").split("\n").map((line) => <p key={line}>{line}</p>)
        : <p>La demande reprend : {detail.display.progress?.current.toLowerCase() ?? "traitement en cours"}…</p>}
    </section>
  );
}

interface Props {
  profile: Profile; profiles: Profile[]; items: Approval[]; shownId?: string; shown?: Detail;
  onProfile: (id: string) => void; onShow: (requestId: string) => void; onDecided: FormProps["onDecided"];
}

export function Validations({ profile, profiles, items, shownId, shown, onProfile, onShow, onDecided }: Props) {
  const canDecide = profile.role === "validateur";
  const validator = profiles.find((item) => item.role === "validateur");
  const visible = items.filter((item) => item.request_id === shownId);
  const others = items.filter((item) => item.request_id !== shownId);
  return (
    <div className="validations">
      {!visible.length && shown && !shown.display.waiting.length && <Outcome detail={shown} />}
      {!items.length && <p className="empty">Aucune action en attente. Une action sensible demandée à l'assistant s'arrêtera ici.</p>}
      {visible.map((item) => (
        <article className="approval" key={item.id}>
          <div className="what">
            <h2 className={item.deletion ? "danger" : undefined}>{item.action}</h2>
            {item.email && <EmailPreview item={item} />}
            {(item.before || item.after) && <Changes item={item} />}
          </div>
          <div className="who">
            <h3>Demandée par {capitalize(item.requested_by ?? "inconnu")}</h3>
            <blockquote>{item.raw_message}</blockquote>
            <p className="step-meta"><code>{item.tool}</code><span className="risk risk-eleve">risque élevé</span></p>
            {canDecide ? <DecisionForm key={item.id} item={item} profile={profile} onDecided={onDecided} /> : (
              <div className="readonly">
                <p>{capitalize(profile.user_id)} peut lire cette action, pas en décider. Seul un validateur peut approuver, modifier ou refuser.</p>
                {validator && <button className="button" onClick={() => onProfile(validator.user_id)}>Passer au profil {capitalize(validator.user_id)}</button>}
              </div>
            )}
          </div>
        </article>
      ))}
      {others.length > 0 && (
        <section className="others">
          <h3>{visible.length ? "Aussi en attente" : "En attente"}</h3>
          {others.map((item) => (
            <button key={item.id} onClick={() => onShow(item.request_id)}><strong>{item.action}</strong><span>{item.raw_message}</span></button>
          ))}
        </section>
      )}
    </div>
  );
}
