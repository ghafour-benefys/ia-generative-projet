import { ReactNode, useEffect, useState } from "react";
import { api, duration, Indicators } from "./api";

const percent = (rate: number | null) => (rate === null ? "—" : `${(rate * 100).toFixed(1).replace(".", ",")} %`);
interface Row { label: string; good: number; bad: number }

function Figure({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return <figure><figcaption><strong>{title}</strong><span>{note}</span></figcaption>{children}</figure>;
}

/** Barres en deux familles ; le nombre est écrit au bout de chaque barre. */
function Bars({ rows, names }: { rows: Row[]; names?: [string, string] }) {
  const max = Math.max(1, ...rows.map((row) => row.good + row.bad));
  return (
    <>
      {names && <p className="legend"><span className="good" />{names[0]}<span className="bad" />{names[1]}</p>}
      <ul className="bars">
        {rows.map(({ label, good, bad }) => (
          <li key={label} title={names ? `${label} : ${names[0].toLowerCase()} ${good}, ${names[1].toLowerCase()} ${bad}` : `${label} : ${good}`}>
            <span>{label}</span>
            <div>
              {good > 0 && <i className="good" style={{ width: `${(good / max) * 88}%` }} />}
              {bad > 0 && <i className="bad" style={{ width: `${(bad / max) * 88}%` }} />}
              <b>{good + bad}</b>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Durées par agent : trait du minimum au maximum, barre pour la moitié centrale, repère à la médiane. */
function Latency({ agents }: { agents: Indicators["details"]["agents"] }) {
  const max = Math.max(1, ...agents.map((agent) => agent.max_ms));
  const at = (ms: number) => `${(ms / max) * 100}%`;
  return (
    <ul className="bars latency">
      {agents.map((agent) => (
        <li key={agent.agent} title={`de ${duration(agent.min_ms)} à ${duration(agent.max_ms)}, moitié centrale de ${duration(agent.q1_ms)} à ${duration(agent.q3_ms)}`}>
          <span>{agent.agent} ({agent.calls})</span>
          <div>
            <i className="range" style={{ left: at(agent.min_ms), right: `calc(100% - ${at(agent.max_ms)})` }} />
            <i className="middle" style={{ left: at(agent.q1_ms), right: `calc(100% - ${at(agent.q3_ms)})` }} />
            <i className="median" style={{ left: at(agent.median_ms) }} />
          </div>
          <b>{duration(agent.median_ms)}</b>
        </li>
      ))}
    </ul>
  );
}

export function IndicatorsView() {
  const [data, setData] = useState<Indicators | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.indicators().then(setData, (reason: Error) => setError(reason.message)); }, []);
  if (error) return <p className="alert" role="alert">{error}</p>;
  if (!data) return <p className="empty">Calcul des indicateurs…</p>;
  if (!data.requests) return <p className="empty">Les indicateurs apparaîtront après la première demande.</p>;
  const { llm, clarification, approvals, tools, details } = data;
  const cards: [string, string, string][] = [
    ["Demandes", String(data.requests), "dans le journal"],
    ["Durée moyenne par appel", duration(llm.average_ms), `${llm.calls} appel(s) au modèle`],
    ["Taux de relance", percent(llm.retry_rate), `${llm.retries} sortie(s) refusée(s) sur ${llm.calls}`],
    ["Taux de clarification", percent(clarification.rate), `${clarification.requests} demande(s) sur ${data.requests}`],
    ["Taux d'approbation", percent(approvals.approval_rate), `${approvals.approved + approvals.edited} sur ${approvals.decisions}, dont ${approvals.edited} après modification`],
    ["Taux de refus", percent(approvals.refusal_rate), `${approvals.rejected + approvals.expired} sur ${approvals.decisions}, dont ${approvals.expired} expirée(s)`],
    ["Taux d'échec des outils", percent(tools.failure_rate), `${tools.failures} échec(s) sur ${tools.calls} appel(s)`],
  ];
  const decisions: Row[] = [
    { label: "Approuvée", good: approvals.approved, bad: 0 }, { label: "Modifiée puis approuvée", good: approvals.edited, bad: 0 },
    { label: "Refusée", good: 0, bad: approvals.rejected }, { label: "Expirée", good: 0, bad: approvals.expired },
  ];
  return (
    <>
      <dl className="indicators">{cards.map(([label, value, note]) => <div key={label}><dt>{label}</dt><dd>{value}</dd><dd className="hint">{note}</dd></div>)}</dl>
      <div className="figures">
        {details.agents.length > 0 && <Figure title="Durée des appels au modèle, par agent" note="Repère : médiane, écrite à droite. Barre : moitié centrale. Trait : du plus court au plus long."><Latency agents={details.agents} /></Figure>}
        {approvals.decisions > 0 && <Figure title="Décisions des validateurs" note="Une expiration compte comme un refus."><Bars rows={decisions} names={["Approbation", "Refus"]} /></Figure>}
        {details.tools.length > 0 && <Figure title="Appels d'outils" note="Toutes demandes confondues."><Bars rows={details.tools.map((t) => ({ label: t.tool, good: t.calls - t.failures, bad: t.failures }))} names={["Réussi", "En échec"]} /></Figure>}
        {details.days.length > 0 && <Figure title="Demandes par jour" note="Jour du premier événement, en heure UTC."><Bars rows={details.days.map((d) => ({ label: `${d.day.slice(8)}/${d.day.slice(5, 7)}`, good: d.requests, bad: 0 }))} /></Figure>}
      </div>
    </>
  );
}
