import React, { useState } from "react";
import { api } from "./api.js";
import { COUNTRIES } from "./labels.js";

const opening = "Parlez-moi de votre projet. Que voulez-vous faire à l’étranger et dans quel délai ?";
const dollars = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const multiplier = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });

function GdpComparison({ comparison }) {
  const { reference, reference_value, factor, minimum, year, source, matches } = comparison;
  const renderMatches = rows => <ul className="orientation-comparison-list">
    {rows.map(({ code, value, ratio }) => <li key={code}>
      <strong>{COUNTRIES[code] || code}</strong>
      <span>{dollars.format(value)} · {multiplier.format(ratio)}×</span>
    </li>)}
  </ul>;
  return <section className="orientation-comparison" aria-label="Comparaison du PIB par habitant">
    <h3>PIB par habitant · {year}</h3>
    <p>Référence {COUNTRIES[reference]} ({dollars.format(reference_value)}). Un seuil de {multiplier.format(factor)}× correspond à {dollars.format(minimum)} par habitant.</p>
    <p>{matches.length ? `${matches.length} destinations atteignent le seuil dans les données disponibles.` : "Aucune destination ne satisfait ce seuil dans les données disponibles."}</p>
    {matches.length > 0 && renderMatches(matches.slice(0, 10))}
    {matches.length > 10 && <details>
      <summary>Voir les {matches.length - 10} autres destinations</summary>
      {renderMatches(matches.slice(10))}
    </details>}
    <p className="muted">Comparaison économique en dollars US courants. Les conditions d’admission s’examinent ensuite. <a href={source} target="_blank" rel="noreferrer">Banque mondiale, {year}</a></p>
  </section>;
}

export default function Orientation({ onChoose }) {
  const [turns, setTurns] = useState([]);
  const [state, setState] = useState({ question: opening });
  const [draft, setDraft] = useState("");
  const [extra, setExtra] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function advance(confirmed = false) {
    const answer = draft.trim();
    if (!confirmed && !answer) return;
    const answers = [...turns.map(turn => turn.answer), ...(confirmed ? [] : [answer])];
    setBusy(true);
    setError("");
    try {
      const result = await api.interview(answers, confirmed);
      if (!confirmed && result.accepted === answers.length) {
        setTurns([...turns, { question: state.question, comparison: state.comparison, answer }]);
        setDraft("");
      }
      setState(result);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function revise(index) {
    setDraft(turns[index].answer);
    setState({ question: turns[index].question, comparison: turns[index].comparison });
    setTurns(turns.slice(0, index));
    setError("");
  }

  function choose(code) {
    const context = [state.transcript.projet, extra.trim()].filter(Boolean).join("\n");
    onChoose(code, state.motive, state.preferences, context, state.transcript);
  }

  return (
    <section aria-labelledby="orientation-title">
      <h2 id="orientation-title">Entretien d’orientation</h2>
      <p className="hint">Répondez avec vos mots. Si une information est encore inconnue, indiquez-le. Évitez de partager vos numéros de documents.</p>
      <div className="orientation-chat" aria-live="polite">
        {turns.map(({ question, comparison, answer }, index) => (
          <div key={index}>
            {comparison && <GdpComparison comparison={comparison} />}
            <p className="chat-question">{question}</p>
            <p className="chat-answer">{answer}</p>
            <button type="button" className="link" disabled={busy} onClick={() => revise(index)}>Reprendre à cette réponse</button>
          </div>
        ))}
        {state.comparison && <GdpComparison comparison={state.comparison} />}
        {state.question && <p className="chat-question">{state.question}</p>}
      </div>
      {!state.ready && !state.suggestions && (
        <form onSubmit={event => { event.preventDefault(); advance(); }}>
          <label>Votre réponse<textarea required maxLength={1500} value={draft} onChange={event => setDraft(event.target.value)} /></label>
          <button className="primary" disabled={busy}>Envoyer ma réponse</button>
        </form>
      )}
      {state.ready && <dl className="facts-list">
        {Object.entries(state.summary).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>}
      {state.ready && <button className="primary" disabled={busy} onClick={() => advance(true)}>Confirmer mes réponses et voir les pistes</button>}
      {busy && <p role="status">Analyse de votre réponse…</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {state.suggestions && (
        <>
          <h3>Destinations à explorer</h3>
          <p className="hint">Le classement se fonde sur les langues, les préférences géographiques et les contacts identifiés. Le budget et les contraintes restent à examiner avec le consultant.</p>
          {state.suggestions.length === 0 && <p>Aucune piste ne ressort des préférences indiquées. Vous pouvez préparer votre dossier sans choisir de pays.</p>}
          <label>Autres précisions pour le consultant (facultatif)
            <textarea value={extra} maxLength={1000} onChange={event => setExtra(event.target.value)} />
          </label>
          {state.suggestions.map(({ code, reasons }) => (
            <article key={code} className="req">
              <h4>{COUNTRIES[code]}</h4>
              <ul>{reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
              <button onClick={() => choose(code)}>Préparer une demande</button>
            </article>
          ))}
          <button onClick={() => choose("ZZ")}>Continuer sans choisir de pays</button>
        </>
      )}
    </section>
  );
}
