import { useEffect, useState } from "react";
import { api, Integration, Profile } from "./api";

interface Guide { name: string; role: string; steps: string[] }

const GUIDES: Record<string, Guide> = {
  gmail: {
    name: "Gmail", role: "Envoie les emails approuvés depuis une adresse Gmail.",
    steps: ["Activer la validation en deux étapes du compte Google, puis créer un mot de passe d'application.",
      "Dans .env : EMAIL_CONNECTOR=gmail, GMAIL_ADDRESS et GMAIL_APP_PASSWORD."],
  },
  slack: {
    name: "Slack", role: "Prévient un canal quand une validation est attendue, puis donne son résultat. Le texte de la demande n'est pas envoyé.",
    steps: ["Sur api.slack.com/apps, créer une application, lui donner le droit chat:write et l'installer.",
      "Inviter le bot dans le canal, puis copier l'identifiant du canal.",
      "Dans .env : NOTIFY_CONNECTOR=slack, SLACK_BOT_TOKEN et SLACK_CHANNEL."],
  },
  trello: {
    name: "Trello", role: "Range les tâches dans un tableau : une liste par statut.",
    steps: ["Créer un tableau avec trois listes : à faire, en cours, terminé.",
      "Dans .env : TASKS_CONNECTOR=trello, TRELLO_KEY, TRELLO_TOKEN, TRELLO_BOARD_ID et les trois TRELLO_LIST_…"],
  },
  hubspot: {
    name: "HubSpot", role: "Lit et modifie les contacts du CRM.",
    steps: ["Créer un jeton d'accès avec lecture et écriture des contacts.",
      "Choisir une propriété qui accepte actif, inactif et prospect.",
      "Dans .env : CRM_CONNECTOR=hubspot, HUBSPOT_TOKEN et HUBSPOT_STATUS_PROPERTY."],
  },
  imap: {
    name: "Boîte de réception", role: "Transforme chaque email non lu en demande, toutes les 60 secondes.",
    steps: ["Utiliser une boîte réservée à l'agent : tous ses messages non lus deviennent des demandes et passent à « lu ».",
      "Dans .env : IMAP_HOST (imap.gmail.com pour Gmail), IMAP_USER et IMAP_PASSWORD."],
  },
  smtp: {
    name: "Autre messagerie", role: "Envoie les emails approuvés par un serveur SMTP, à la place de Gmail.",
    steps: ["Dans .env : EMAIL_CONNECTOR=smtp, SMTP_HOST, SMTP_USER, SMTP_PASSWORD et SMTP_FROM."],
  },
};
const STATES = { off: "Non activé", incomplete: "Incomplet", configured: "Configuré" };

function Service({ item, guide, profile }: { item: Integration; guide: Guide; profile: Profile }) {
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [busy, setBusy] = useState(false);
  async function test() {
    setBusy(true);
    setResult(await api.testIntegration(profile, item.key)
      .catch((problem: Error) => ({ ok: false, message: problem.message })));
    setBusy(false);
  }
  const testable = item.state === "configured" && item.key !== "imap";
  return (
    <li className="service">
      <h3>{guide.name}</h3>
      <div>
        <p>{guide.role}</p>
        <details>
          <summary>Comment l'activer</summary>
          <ol>{guide.steps.map((step) => <li key={step}>{step}</li>)}<li>Relancer l'API avec docker compose up -d.</li></ol>
        </details>
      </div>
      <div>
        <p className={`service-state state-${item.state}`}>{STATES[item.state]}</p>
        {item.missing.length > 0 && <p className="hint">À renseigner : {item.missing.join(", ")}</p>}
        {testable && (profile.role === "validateur"
          ? <button className="button" disabled={busy} onClick={test}>{busy ? "Connexion…" : "Tester la connexion"}</button>
          : <p className="hint">Un validateur peut tester la connexion.</p>)}
        {result && <p role="status" className={result.ok ? "state-configured" : "state-incomplete"}>{result.message}</p>}
      </div>
    </li>
  );
}

export function Integrations({ profile }: { profile: Profile }) {
  const [items, setItems] = useState<Integration[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.integrations().then(setItems, (reason: Error) => setError(reason.message)); }, []);
  if (error) return <p className="alert" role="alert">{error}</p>;
  if (!items) return <p className="empty">Lecture de la configuration…</p>;
  return (
    <section className="integrations">
      <h2>Services reliés à l'agent</h2>
      <p className="hint">Sans service activé, les actions sont simulées. Les identifiants se règlent dans le fichier .env et ne s'affichent jamais ici. Un service réel garde les mêmes règles de validation.</p>
      <ul>
        {Object.entries(GUIDES).map(([key, guide]) => {
          const item = items.find((candidate) => candidate.key === key);
          return item && <Service key={key} item={item} guide={guide} profile={profile} />;
        })}
      </ul>
    </section>
  );
}
