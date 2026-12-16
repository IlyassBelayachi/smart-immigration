import React, { useState } from "react";
import { api } from "./api.js";
import { COUNTRIES, MOTIVES } from "./labels.js";

// Zones couvertes par l'assistant de recherche (sources officielles). Le motif n'existe que pour DE, ES, IT.
const ZONES = { CA: COUNTRIES.CA, US: "États-Unis", SCHENGEN: "Visa Schengen (général)", FR: COUNTRIES.FR, DE: COUNTRIES.DE, ES: COUNTRIES.ES, IT: COUNTRIES.IT };
const WITH_MOTIVE = ["DE", "ES", "IT"];

const date = (iso) => new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });

export default function Assistant({ country: suggested }) {
  const [country, setCountry] = useState(ZONES[suggested] ? suggested : "CA");
  const [motive, setMotive] = useState("");
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function ask(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await api.ask({ question: question.trim(), country, pathway: WITH_MOTIVE.includes(country) && motive ? motive : null, top_k: 3 }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const verdict = result?.verdict;
  const response = result?.response;
  const blocked = verdict?.status === "blocked";

  return (
    <div className="assistant">
      <h2>Questions sur les règles</h2>
      <p className="muted">
        Les réponses viennent uniquement de pages officielles, citées avec leur date de lecture. Si rien de sûr n'est trouvé, l'assistant le dit au lieu de deviner.
        Les sources sont en anglais ; un consultant reste responsable de la décision.
      </p>
      <form onSubmit={ask}>
        <div className="grid2">
          <label>Pays ou zone
            <select value={country} onChange={(e) => { setCountry(e.target.value); setMotive(""); setResult(null); }}>
              {Object.entries(ZONES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
          </label>
          {WITH_MOTIVE.includes(country) && (
            <label>Motif (facultatif)
              <select value={motive} onChange={(e) => setMotive(e.target.value)}>
                <option value="">Tous les motifs</option>
                {Object.entries(MOTIVES).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
              </select>
            </label>
          )}
        </div>
        <label>Votre question
          <textarea value={question} onChange={(e) => setQuestion(e.target.value)} required minLength={3} maxLength={500} rows={3}
            placeholder="Exemple : What is the Blue Card salary threshold in Germany?" />
        </label>
        <button className="primary" disabled={busy || question.trim().length < 3}>{busy ? "Recherche…" : "Poser la question"}</button>
      </form>

      {error && <p className="error" role="alert">{error}</p>}

      {response && (
        <section className="answer" aria-live="polite">
          {blocked && (
            <div className="notice" role="alert">
              <strong>Réponse bloquée par le Contrôleur.</strong> Elle n'est pas affichée car une vérification a échoué ; un consultant doit regarder.
              <ul>{verdict.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            </div>
          )}
          {!blocked && response.answered && (
            <>
              <p className="answer-text">{response.answer}</p>
              <p>
                <span className={"chip " + (verdict.status === "ok" ? "ok" : "warn")}>
                  {verdict.status === "ok" ? "Vérifiée par le Contrôleur" : "À relire par un humain"}
                </span>
              </p>
              {verdict.status === "review" && <div className="notice"><ul>{verdict.reasons.map((r) => <li key={r}>{r}</li>)}</ul></div>}
              <h3>Sources</h3>
              <ul className="sources">
                {response.evidence.map((e) => (
                  <li key={e.chunk_id}>
                    <a href={e.url} target="_blank" rel="noopener noreferrer">{e.title}</a>
                    {e.section ? ` · ${e.section}` : ""}
                    <small>Lue le {date(e.retrieved_at)}{e.page_modified ? ` · page modifiée le ${e.page_modified}` : ""}</small>
                  </li>
                ))}
              </ul>
            </>
          )}
          {!response.answered && (
            <div className="notice">
              <strong>Pas de réponse fiable.</strong> {response.abstention_reason}
              <br />Reformulez avec le nom du document ou du critère, ou demandez à un consultant.
            </div>
          )}
        </section>
      )}
    </div>
  );
}
