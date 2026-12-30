import React from "react";
import { COUNTRIES, VERDICT } from "./labels.js";

// Ce qui bloque d'abord, puis ce qui manque, puis ce qui est en règle.
const ORDER = ["DOES_NOT_MEET", "UNKNOWN", "MEETS"];

const ruleDate = version => version.split("-").reverse().join("/");

export default function Recommendation({ rec }) {
  if (!rec || !rec.summary) return null;
  const results = [...(rec.results ?? [])].sort((a, b) => ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict));
  const count = verdict => results.filter(r => r.verdict === verdict).length;
  return (
    <div className="rec">
      <p><strong>Avis de l'assistant :</strong> {rec.summary}</p>
      {rec.suggestions?.length > 0 && <section>
        <h4>Destinations à explorer</h4>
        <ul>{rec.suggestions.map(({ code, reasons }) => <li key={code}><strong>{COUNTRIES[code]}</strong> · {reasons.join(" · ")}</li>)}</ul>
      </section>}
      {results.length > 0 && (
        <>
        <p className="hint">{results.length} critères : {count("DOES_NOT_MEET")} non remplis · {count("UNKNOWN")} à préciser · {count("MEETS")} remplis{rec.rule_version && ` · règles du ${ruleDate(rec.rule_version)}`}</p>
        <ul>
          {results.map((r) => (
            <li key={r.rule_id} className={"v-" + r.verdict}>
              <span className="badge">{VERDICT[r.verdict] || r.verdict}</span> {r.title}
              <div className="muted">{r.explanation}</div>
              {r.source_urls?.map(url => <div key={url}><a href={url} target="_blank" rel="noreferrer">Source officielle</a></div>)}
            </li>
          ))}
        </ul>
        </>
      )}
      {rec.provided_fields && <details open={results.length === 0}>
        <summary>Réponses du formulaire</summary>
        <dl className="facts-list">
          {Object.entries(rec.provided_fields).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
        {rec.missing_fields?.length > 0 && <p>Non renseigné · {rec.missing_fields.join(", ")}</p>}
      </details>}
    </div>
  );
}
