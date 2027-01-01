import { Station } from "./stations";

/** Barrière : baissée tant que personne n'a décidé, levée après une approbation. */
function Gate({ state }: { state: Station["state"] }) {
  return (
    <svg className={`gate gate-${state}`} viewBox="0 0 90 76" aria-hidden="true">
      <g className="gate-arm">
        <rect x="37" y="10" width="16" height="64" rx="3" className="gate-bar" />
        {[24, 42, 60].map((y) => <rect key={y} x="37" y={y} width="16" height="8" className="gate-stripe" />)}
      </g>
      <circle cx="45" cy="12" r="11" className="gate-pivot" />
    </svg>
  );
}

const SIGNS: Partial<Record<Station["state"], string>> = { done: "✓", refused: "✕", failed: "!", ask: "?" };

export function Circuit({ path, title, clock }: { path: Station[]; title: string; clock: string }) {
  return (
    <section className="circuit" aria-label="Parcours de la demande">
      <p className="circuit-title">
        <span>{title}</span>
        {clock && <strong role="timer">{clock}</strong>}
      </p>
      <ol>
        {path.map((station) => (
          <li key={station.key} className={`station is-${station.state}`}>
            <span className="track" />
            {station.key === "validation"
              ? <Gate state={station.state} />
              : <span className="marker">{SIGNS[station.state]}</span>}
            <span className="station-label">{station.label}</span>
            <span className="station-note">{station.note}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
