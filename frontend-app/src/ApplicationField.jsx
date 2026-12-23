import React, { useId, useRef } from "react";
import { countryOptions } from "./countries.js";

const choices = {
  situation: ["Étudiant", "Salarié", "Indépendant", "En recherche d’emploi", "Autre situation"],
  admission: ["À rechercher", "Candidature en préparation", "Candidature envoyée", "Admission conditionnelle", "Admission reçue"],
  housing: ["À organiser", "Résidence étudiante", "Location", "Chez un proche", "Autre hébergement"],
  accommodation: ["À organiser", "Hôtel ou hébergement réservé", "Chez un proche", "Autre hébergement"],
  funding: ["Fonds personnels", "Soutien familial", "Bourse", "Prêt étudiant", "Financement mixte", "Autre source"],
  relationship: ["Conjoint ou partenaire", "Enfant", "Parent", "Autre lien familial"],
};

const descriptions = {
  obstacles: "Décrivez les difficultés prévues et les solutions envisagées.",
  career: "Indiquez vos expériences et responsabilités principales.",
  previous_applications: "Indiquez le pays, l’année et la décision, le cas échéant.",
  business_plan: "Résumez le marché, les prévisions et le financement.",
  family_timeline: "Indiquez les étapes marquantes et votre projet de vie.",
  itinerary: "Indiquez les villes et les étapes du séjour.",
  work_terms: "Précisez le contrat, la rémunération et sa durée.",
  study_goal: "Décrivez ce que vous comptez faire après le diplôme.",
  study_cost: "Précisez les frais du programme et les bourses demandées ou obtenues.",
  return_plan: "Indiquez votre projet au terme du séjour.",
  visit_reason: "Décrivez brièvement le motif du séjour.",
  business: "Présentez brièvement l’activité envisagée.",
  pathway: "Précisez le parcours envisagé ou vos questions.",
};

/** Libellé d'un champ, avec l'étoile s'il est obligatoire (lue « obligatoire » grâce à l'attribut required du champ). */
export const FieldTitle = ({ label, required }) => <>{label}{required && <span className="required-mark" aria-hidden="true"> *</span>}</>;

export function DateField({ label, value, onChange, min, required }) {
  const id = useId();
  const input = useRef(null);
  return <div className="application-field date-field">
    <label htmlFor={id}><FieldTitle label={label} required={required} /></label>
    <div className="date-control">
      <input ref={input} id={id} type="date" value={value} onChange={onChange} min={min} max="9999-12-31" required={required} />
      <button type="button" className="calendar-trigger" aria-label={`Ouvrir le calendrier · ${label}`} onClick={() => {
        try { input.current.showPicker(); }
        catch { input.current.focus(); }
      }}>Calendrier</button>
    </div>
  </div>;
}

export function MoneyField({ label, value, onChange, currencies = ["CAD"], currency = currencies[0], onCurrencyChange, required }) {
  const id = useId();
  return <div className="application-field">
    <label htmlFor={id}><FieldTitle label={label} required={required} /></label>
    <div className="money-control">
      <input id={id} type="number" min="0" step="0.01" inputMode="decimal" placeholder="0,00" value={value} onChange={onChange} required={required} />
      {onCurrencyChange
        ? <select aria-label={`Devise · ${label}`} value={currency} onChange={onCurrencyChange}>
          {currencies.map(code => <option key={code}>{code}</option>)}
        </select>
        : <span className="input-unit">{currency}</span>}
    </div>
  </div>;
}

const currencies = ["MAD", "CAD", "USD", "EUR", "GBP", "CHF", "JPY", "AED"];
const units = { duration: "mois", experience: "ans", accompanying: "personnes" };

export function ApplicationField({ name, label, value, onChange, required = false }) {
  const [start = "", end = ""] = value.split(" / ");
  const [amount = "", currency = "MAD"] = value.split(" ");
  if (name === "departure") return <DateField label={label} required={required} value={value} onChange={event => onChange(event.target.value)} />;
  if (name === "study_dates" || name === "visit_dates") return (
    <fieldset className="application-field field-wide date-range">
      <legend>{label}</legend>
      <div className="grid2">
        <DateField label="Date de début" value={start} onChange={event => {
          const next = event.target.value;
          onChange(next || end ? `${next} / ${end && end >= next ? end : ""}` : "");
        }} />
        <DateField label="Date de fin" value={end} min={start || undefined} onChange={event => {
          const next = event.target.value;
          onChange(start || next ? `${start} / ${next}` : "");
        }} />
      </div>
    </fieldset>
  );
  if (name === "budget" || name === "investment") return <MoneyField label={label} required={required} value={amount} currencies={currencies}
    currency={currency} onChange={event => onChange(`${event.target.value} ${currency}`)}
    onCurrencyChange={event => onChange(`${amount} ${event.target.value}`)} />;
  if (name === "nationality") return <label className="application-field"><FieldTitle label={label} required={required} />
    <select required={required} value={value} onChange={event => onChange(event.target.value)}>
      <option value="">Sélectionner un pays</option>
      {countryOptions.map(([code, country]) => <option key={code} value={country}>{country}</option>)}
    </select>
  </label>;
  if (choices[name]) return <label className="application-field"><FieldTitle label={label} required={required} />
    <select required={required} value={value} onChange={event => onChange(event.target.value)}>
      <option value="">Sélectionner une option</option>
      {choices[name].map(option => <option key={option}>{option}</option>)}
    </select>
  </label>;
  const unit = units[name];
  if (unit) return <label className="application-field"><FieldTitle label={label} required={required} />
    <span className="money-control">
      <input type="number" required={required} min="0" step="1" inputMode="numeric" value={value.split(" ")[0]}
        onChange={event => onChange(event.target.value === "" ? "" : `${event.target.value} ${unit}`)} />
      <span className="input-unit" aria-hidden="true">{unit}</span>
    </span>
  </label>;
  return <label className={`application-field${descriptions[name] ? " field-wide" : ""}`}><FieldTitle label={label} required={required} />
    {descriptions[name]
      ? <textarea required={required} value={value} rows={3} maxLength={1200} placeholder={descriptions[name]} onChange={event => onChange(event.target.value)} />
      : <input required={required} value={value} maxLength={240} onChange={event => onChange(event.target.value)} />}
  </label>;
}
