import React from "react";
import { DateField, MoneyField } from "./ApplicationField.jsx";

export const findPathway = (pathways, motive, destination) =>
  pathways?.find(item => item.motive === motive && item.destinations.includes(destination));

const FLAGS = { yes: true, no: false, not_required: "not_required" };

/** Réponse du serveur -> valeur du champ. */
export const rawAnswer = value => value === true ? "yes" : value === false ? "no" : value ?? "";

/** Questions à afficher : celles qui ne sont pas déjà posées ailleurs et dont la condition est remplie. */
export const visibleQuestions = (pathway, answers) => (pathway?.questions ?? [])
  .filter(item => !item.derived && (!item.show_if || item.show_if.in.includes(parse(pathway, item.show_if.field, answers))));

function parse(pathway, key, answers) {
  const raw = answers[key];
  if (raw === undefined || raw === "") return undefined;
  const { type } = pathway.questions.find(item => item.key === key);
  if (type === "flag") return FLAGS[raw];
  return type === "amount" ? Number(raw) : raw;
}

/** Réponses envoyées au serveur. Une question laissée vide n'est pas envoyée : elle reste « à préciser ». */
export function criteriaPayload(pathway, answers, stayEnd) {
  const entries = visibleQuestions(pathway, answers).map(item => [item.key, parse(pathway, item.key, answers)]);
  if (stayEnd && pathway.questions.some(item => item.key === "stay_end")) entries.push(["stay_end", stayEnd]);
  return Object.fromEntries(entries.filter(([, value]) => value !== undefined));
}

export function criteriaRecap(pathway, answers) {
  return visibleQuestions(pathway, answers).filter(item => answers[item.key]).map(item => {
    const raw = answers[item.key];
    const text = item.type === "flag" ? { yes: "Oui", no: "Non", not_required: "Non demandé" }[raw]
      : item.type === "choice" ? item.options[raw] : item.type === "amount" ? `${raw} ${item.unit}` : raw;
    return [item.label, text];
  });
}

export default function PathwayCriteria({ pathway, answers, onChange, hint }) {
  const set = key => event => onChange(key, event.target.value);
  return <fieldset className="application-section">
    <legend>{pathway.title}</legend>
    <p className="hint">{hint ?? `Critères vérifiés sur les pages officielles le ${pathway.reviewed.split("-").reverse().join("/")}. Laissez vide si vous ne savez pas.`}</p>
    <div className="grid2">
      {visibleQuestions(pathway, answers).map(item => {
        const value = answers[item.key] ?? "";
        if (item.type === "date") return <DateField key={item.key} label={item.label} value={value} onChange={set(item.key)} />;
        if (item.type === "amount") return <MoneyField key={item.key} label={item.label} value={value} currencies={[item.unit]} onChange={set(item.key)} />;
        return <label key={item.key} className="application-field">{item.label}
          <select value={value} onChange={set(item.key)}>
            <option value="">Je ne sais pas</option>
            {item.type === "choice"
              ? Object.entries(item.options).map(([code, label]) => <option key={code} value={code}>{label}</option>)
              : <><option value="yes">Oui</option><option value="no">Non</option>
                {item.not_required && <option value="not_required">Non demandé</option>}</>}
          </select>
        </label>;
      })}
    </div>
  </fieldset>;
}
