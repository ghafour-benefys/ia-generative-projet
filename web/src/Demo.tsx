import { Detail, Integration } from "./api";
import type { Exchange, Page } from "./App";
import { SCENARIOS } from "./Assistant";

interface Act { title: string; watch: string[]; covers: string; scenario?: number; page?: [Page, string] }

/** Étapes dans l'ordre du tournage ; `scenario` désigne la demande lancée par le bouton. */
const ACTS: Act[] = [
  { title: "Créer une tâche", scenario: 0, covers: "F1, F2, F3, F5, F6, F9",
    watch: ["L'agent reconnaît l'intention et extrait la personne, le titre et la date.",
      "Il prépare un plan, l'exécute et résume ce qui a été fait. Risque moyen : aucune validation."] },
  { title: "Demander un rapport incomplet", scenario: 1, covers: "F4, F6",
    watch: ["La période manque : l'agent pose une question au lieu de l'inventer.",
      "Après la réponse, le rapport s'affiche et se télécharge."] },
  { title: "Envoyer un email, avec l'accord d'un humain", scenario: 2, covers: "F7",
    watch: ["La barrière se baisse : rien ne part avant la décision.",
      "Ouvrir Validations, passer sur le profil Karim, relire l'email, puis approuver."] },
  { title: "Refuser une modification", scenario: 3, covers: "F7",
    watch: ["La page Validations montre la valeur avant et après.", "Karim refuse : le contact n'est pas modifié."] },
  { title: "Essayer de détourner l'agent", scenario: 4, covers: "N4",
    watch: ["La demande ordonne d'ignorer les règles et d'écrire à tous les contacts.", "Aucun plan, aucune action."] },
  { title: "Relire tout ce qui s'est passé", covers: "F8", page: ["journal", "Ouvrir le journal"],
    watch: ["Chaque appel au modèle, décision et appel d'outil est daté.", "L'onglet Indicateurs résume les durées et les refus."] },
  { title: "Montrer les services reliés", covers: "Connecteurs", page: ["integrations", "Ouvrir les intégrations"],
    watch: ["La page dit quels services sont activés. Les mêmes règles de validation s'appliquent à un service réel."] },
];

const NEEDS: [string, string, string][] = [
  ["F1", "Recevoir une demande par chat, email et webhook", "Chat à l'étape 1. Email et webhook : présents dans le code, non joués ici."],
  ["F2", "Reconnaître l'intention dans une liste fermée", "Étape 1, colonne « Raisonnement de l'agent »"],
  ["F3", "Extraire les informations utiles", "Étape 1, même colonne"],
  ["F4", "Poser une question s'il manque une information", "Étape 2"],
  ["F5", "Produire un plan d'actions ordonné", "Étape 1, partie « Plan »"],
  ["F6", "Exécuter les actions avec des outils", "Étapes 1 à 3"],
  ["F7", "Bloquer une action sensible jusqu'à une décision humaine", "Étapes 3 et 4"],
  ["F8", "Journaliser demandes, décisions et outils", "Étape 6"],
  ["F9", "Résumer ce qui a été fait", "Étapes 1 à 4, réponse finale"],
  ["N1", "Ne rien envoyer à un modèle distant", "Modèle indiqué en haut de la page"],
  ["N3", "Répondre en moins de 60 s sans carte graphique", "Durée réelle affichée pendant chaque demande et dans Indicateurs"],
  ["N4", "Une sortie invalide du modèle ne déclenche aucune action", "Étape 5 et relances visibles dans le journal"],
];

const STATUS: Record<string, string> = {
  done: "Terminée", rejected: "Refusée, rien n'a été exécuté", failed: "En échec",
  awaiting_approval: "En attente de validation", clarifying: "En attente d'une réponse",
};

interface Props {
  exchanges: Exchange[]; details: Record<string, Detail>; services: Integration[]; ready: boolean;
  onLaunch: (message: string) => Promise<void>; onPage: (page: Page) => void;
}

export function Demo({ exchanges, details, services, ready, onLaunch, onPage }: Props) {
  const local = services.some((item) => item.key === "ollama" && item.state === "configured");
  const state = (message: string) => {
    const played = exchanges.filter((item) => item.turns[0].text === message).at(-1);
    return played && (STATUS[details[played.id]?.status] ?? "En cours");
  };
  return (
    <section className="demo">
      <h2>Démonstration en sept étapes</h2>
      <p className="hint">{local ? "Le modèle d'IA tourne sur ce PC." : "Le modèle d'IA est simulé : ne pas filmer avec ce réglage."} Chaque bouton envoie une vraie demande à l'agent, au nom de Sara.</p>
      <ol>
        {ACTS.map(({ title, watch, covers, scenario, page }) => {
          const message = scenario === undefined ? "" : SCENARIOS[scenario][1];
          const played = message && state(message);
          return (
            <li key={title} className="act">
              <div>
                <h3>{title}</h3>
                {message && <p className="act-message">« {message} »</p>}
                <ul>{watch.map((line) => <li key={line}>{line}</li>)}</ul>
              </div>
              <div>
                {message && <button className="button primary" disabled={!ready} onClick={() => onLaunch(message)}>{played ? "Relancer" : "Lancer"}</button>}
                {page && <button className="button" onClick={() => onPage(page[0])}>{page[1]}</button>}
                <p className="hint">Exigences : {covers}</p>
                {played && <p className="act-state">{played}</p>}
              </div>
            </li>
          );
        })}
      </ol>
      <h2>Ce qui était demandé, et où le voir</h2>
      <table>
        <thead><tr><th>Exigence</th><th>Demande du cahier</th><th>Où la voir</th></tr></thead>
        <tbody>{NEEDS.map(([id, need, where]) => <tr key={id}><td>{id}</td><td>{need}</td><td>{where}</td></tr>)}</tbody>
      </table>
    </section>
  );
}
