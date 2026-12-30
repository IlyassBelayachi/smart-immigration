import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { ApplicationField, DateField, FieldTitle, MoneyField } from "./ApplicationField.jsx";
import { countryOptions } from "./countries.js";
import { COUNTRIES, MOTIVES, STATUS } from "./labels.js";
import Recommendation from "./Recommendation.jsx";
import Orientation from "./Orientation.jsx";
import Knowledge from "./Knowledge.jsx";
import PathwayCriteria, { criteriaPayload, criteriaRecap, findPathway } from "./PathwayCriteria.jsx";
import { CandidateAppointments } from "./Appointments.jsx";
import Profile from "./Profile.jsx";
import StatusTrack from "./StatusTrack.jsx";
import { useEnter, usePanelMotion } from "./usePanelMotion.js";
import "./application.css";

const stages = [
  ["Projet et calendrier", ["departure", "duration", "obstacles"]],
  ["Profil et expérience", ["nationality", "residence", "situation", "education", "career", "languages", "certifications"]],
  ["Parcours d’immigration", []],
  ["Financement et installation", ["funding", "budget", "accompanying", "housing", "local_support", "previous_applications"]],
  ["Justificatifs et envoi", []],
];

const tri = (v) => (v === "yes" ? true : v === "no" ? false : undefined);

const PROVINCES = {
  AB: "Alberta", BC: "Colombie-Britannique", PE: "Île-du-Prince-Édouard", MB: "Manitoba",
  NB: "Nouveau-Brunswick", NS: "Nouvelle-Écosse", NU: "Nunavut", ON: "Ontario", QC: "Québec",
  SK: "Saskatchewan", NL: "Terre-Neuve-et-Labrador", NT: "Territoires du Nord-Ouest", YT: "Yukon",
};
const LEVELS = { secondary: "Secondaire", college: "Collège", bachelor: "Licence", master: "Master", phd: "Doctorat" };
const CANADIAN_COSTS = {
  funds_available_cad: "Fonds disponibles", tuition_first_year_cad: "Frais de scolarité, 1re année",
  transport_cost_cad: "Trajet aller-retour",
};

function detailValue(key, raw = "") {
  if (key === "budget" || key === "investment") return raw.startsWith(" ") ? "" : raw;
  if (key === "study_dates" || key === "visit_dates") {
    const [start, end] = raw.split(" / ");
    return [start && `Du ${start}`, end && `au ${end}`].filter(Boolean).join(" ");
  }
  return raw.trim();
}

// Reprend le profil sans toucher aux réponses que le candidat a modifiées dans la demande en cours.
function prefill(details, previous, values) {
  const next = { ...details };
  for (const key of new Set([...Object.keys(previous), ...Object.keys(values)])) {
    if (next[key] === undefined || next[key] === previous[key]) next[key] = values[key];
  }
  return next;
}

const pieceLabels = {
  candidate_name: "Nom du candidat", institution: "Établissement", program: "Programme",
  start_date: "Date de début", end_date: "Date de fin", study_period: "Période d’études",
  account_holder: "Titulaire du compte", amount: "Montant", currency: "Devise", issue_date: "Date d’émission",
};

const initialForm = { motive: "study", destination: "ZZ", passport: "", level_of_study: "", has_letter_of_acceptance: "",
    destination_province: "", family_size: "1", funds_available_cad: "", tuition_first_year_cad: "", application_date: "",
    transport_cost_cad: "", project_description: "" };

export default function Candidate({ user, onUser }) {
  const root = useRef(null);
  const stageTitle = useRef(null);
  const [tab, setTab] = useState("requests");
  const [chatOpened, setChatOpened] = useState(false);
  const [requests, setRequests] = useState([]);
  const [saved, setSaved] = useState(null); // profil réutilisable : réponses et documents
  const [excluded, setExcluded] = useState([]); // documents du profil décochés pour cette demande
  const [keepAnswers, setKeepAnswers] = useState(false);
  const prefilled = useRef({});
  const [f, setF] = useState(initialForm);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [formOptions, setFormOptions] = useState(null);
  const [details, setDetails] = useState({});
  const [criteria, setCriteria] = useState({}); // réponses aux critères du parcours pays × motif
  const [step, setStep] = useState(0);
  const [interview, setInterview] = useState(null);
  const [orientation, setOrientation] = useState(null);
  const [reading, setReading] = useState(false);
  const [documentKind, setDocumentKind] = useState("auto");
  const [pieces, setPieces] = useState([]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const load = () => api.myRequests().then(setRequests).catch((e) => setError(e.message));
  const loadProfile = () => api.profile().then(setSaved);
  useEffect(() => { load(); loadProfile().catch(err => setError(err.message)); }, []);
  useEffect(() => {
    if (!saved) return;
    const previous = prefilled.current;
    prefilled.current = saved.values;
    setDetails(current => prefill(current, previous, saved.values));
  }, [saved?.values]);
  useEffect(() => { api.formOptions().then(setFormOptions).catch(err => setError(err.message)); }, []);
  const motiveFields = formOptions?.by_motive?.[f.motive] ?? {};
  const fields = {
    ...formOptions?.common, ...motiveFields,
    ...(f.motive === "visit" && motiveFields.itinerary ? { itinerary: "Itinéraire", visit_dates: "Dates du séjour" } : {}),
  };
  const required = formOptions?.required?.[f.motive] ?? [];
  const recapDetails = Object.entries(fields).map(([key, label]) => [key, label, detailValue(key, details[key])])
    .filter(([, , value]) => value);
  useEffect(() => {
    if (tab === "new") stageTitle.current?.focus();
  }, [tab, step]);

  useEnter(root, ".welcome > *");
  usePanelMotion(root, tab, 18);

  const submit = async (e) => {
    e.preventDefault();
    // Le navigateur arrête déjà les champs vides ; ici on refuse aussi ceux qui ne contiennent que des espaces.
    const blank = [...(step === 0 ? ["project_description"] : []), ...stepFields]
      .filter(key => required.includes(key) && !(key === "project_description" ? f[key].trim() : detailValue(key, details[key])));
    if (blank.length) {
      setError(`Champs obligatoires à remplir : ${blank.map(key => fields[key]).join(", ")}.`);
      return;
    }
    setError("");
    if (step < stages.length - 1) {
      setStep(step + 1);
      return;
    }
    setBusy(true);
    try {
      const p = { project_description: f.project_description.trim() };
      for (const [key, , value] of recapDetails) {
        if (key !== "visit_dates") p[key] = value;
      }
      if (f.motive === "visit" && detailValue("visit_dates", details.visit_dates)) {
        p.itinerary = [detailValue("visit_dates", details.visit_dates), p.itinerary].filter(Boolean).join(" · ");
      }
      if (orientation) p.orientation = orientation;
      if (interview) p.orientation_interview = interview;
      if (f.motive === "study" && f.destination === "CA") {
        if (f.level_of_study) p.level_of_study = f.level_of_study;
        if (tri(f.has_letter_of_acceptance) !== undefined) p.has_letter_of_acceptance = tri(f.has_letter_of_acceptance);
        if (f.destination_province) p.destination_province = f.destination_province;
        if (f.family_size) p.family_size = Number(f.family_size);
        if (f.funds_available_cad !== "") p.funds_available_cad = Number(f.funds_available_cad);
        if (f.tuition_first_year_cad !== "") p.tuition_first_year_cad = Number(f.tuition_first_year_cad);
        if (f.application_date) p.application_date = f.application_date;
        if (f.transport_cost_cad !== "") p.transport_cost_cad = Number(f.transport_cost_cad);
      }
      if (pathway) p.criteria = criteriaPayload(pathway, answers, stayEnd);
      const body = { motive: f.motive, destination: f.destination, profile: p,
        profile_document_ids: attached.filter(item => !ca || !pieces.some(p => p.source === item.id)).map(item => item.id), save_to_profile: keepAnswers && newAnswers.length > 0 };
      if (f.passport) body.passport = f.passport;
      await api.createRequest(body, ca ? pieces : []);
      setPieces([]);
      setDetails(prefilled.current);
      setCriteria({});
      setExcluded([]);
      setKeepAnswers(false);
      setOrientation(null);
      setInterview(null);
      setStep(0);
      onUser(await api.me());
      setF(initialForm);
      if (body.save_to_profile) await loadProfile();
      await load();
      setTab("requests");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const stepFields = step === 2
    ? Object.keys(motiveFields).flatMap(key => key === "itinerary" ? ["visit_dates", key] : [key])
    : stages[step][1];
  const ca = f.motive === "study" && f.destination === "CA";
  const pathway = findPathway(formOptions?.pathways, f.motive, f.destination);
  // La date confirmée dans le profil sert de réponse, sauf si le candidat a écrit autre chose dans cette demande.
  const passportExpiry = saved?.passport.expiry;
  const answers = passportExpiry ? { passport_expiry: passportExpiry, ...criteria } : criteria;
  const stayEnd = (details[f.motive === "visit" ? "visit_dates" : "study_dates"] ?? "").split(" / ")[1];
  const attached = (saved?.documents ?? []).filter(item => !excluded.includes(item.id));
  const newAnswers = recapDetails.filter(([key, , value]) => saved?.fields[key] && value !== saved.values[key]);
  const fromProfile = stepFields.filter(key => fields[key] && saved?.values[key] && details[key] === saved.values[key]);
  const readable = (saved?.documents ?? []).filter(item =>
    (documentKind === "auto" ? ["acceptance", "financial", "transcript"].includes(item.kind) : item.kind === documentKind)
    && !pieces.some(p => p.source === item.id));

  const readFiles = async (files, source) => {
    if (files.length + pieces.length > 6) return setError("Six pièces maximum à analyser par demande.");
    setReading(true);
    setError("");
    const errors = [];
    for (const item of files) {
      try {
        const file = source ? await api.profileDocumentFile(item) : item;
        if (file.size > 2097152) throw new Error("Le fichier dépasse 2 Mio.");
        const result = await api.readSpecimen(documentKind, file);
        if (!result.fields.some(f => f.value?.trim())) throw new Error("Aucun champ reconnu. Vérifiez le type de pièce.");
        setPieces(prev => [...prev, { file, result, source }]);
      } catch (err) { errors.push((item.name ?? item.filename) + " · " + err.message); }
    }
    setError(errors.join(" · "));
    setReading(false);
  };

  return (
    <div ref={root} className="candidate candidate-workspace">
      <div className="welcome">
        <h1>Bonjour {user.full_name.split(" ")[0]}</h1>
        <p><span className="chip ok">Identité vérifiée</span> CIN {user.cin_masked}</p>
      </div>

      <nav className="subnav" role="tablist">
        {[["requests", `Mes demandes${requests.length ? ` (${requests.length})` : ""}`], ["new", "Nouvelle demande"], ["orientation", "Choisir une destination"], ["assistant", "Questions sur les règles"], ["appointments", "Rendez-vous"], ["profile", "Mon profil"]].map(([k, v]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => { setTab(k); if (k === "assistant") setChatOpened(true); }}>{v}</button>
        ))}
      </nav>

      <section className="panel">
        {tab === "orientation" && <Orientation onChoose={(destination, motive, preferences, extra, transcript) => {
          setInterview(transcript);
          setStep(0);
          setOrientation(preferences);
          setF(current => ({ ...current, destination, motive, project_description: [current.project_description, extra].filter(Boolean).join("\n").slice(0, 2500) }));
          setTab("new");
        }} />}
        {/* Gardé ouvert une fois affiché : changer d'onglet ne doit pas effacer la conversation. */}
        {(chatOpened || tab === "assistant") && <div hidden={tab !== "assistant"}>
          <Knowledge suggestedCountry={f.destination} embedded canEscalate />
        </div>}
        {tab === "appointments" && <CandidateAppointments />}
        {tab === "requests" && (
          <>
            <h2>Mes demandes</h2>
            {error && <p className="error" role="alert">{error}</p>}
            {requests.length === 0 && <div className="candidate-empty">
              <p>Aucune demande pour l’instant.</p>
              <button className="primary" onClick={() => setTab("new")}>Créer ma première demande</button>
            </div>}
            {requests.map((r) => (
              <article key={r.id} className="req">
                <h3>{MOTIVES[r.motive]} · {COUNTRIES[r.destination] || r.destination} <span className={"status s-" + r.status}>{STATUS[r.status]}</span></h3>
                <StatusTrack status={r.status} />
                <Recommendation rec={r.recommendation} />
                {r.documents.length > 0 && <p>Documents joints : {r.documents.map(item => `${item.label} (${item.filename})`).join(", ")}</p>}
                {r.decisions.map((d, i) => <p key={i} className="decision"><strong>Consultant :</strong> {STATUS[d.decision]}. {d.reason}</p>)}
                {r.profile?.supplements?.map((message, i) => <p key={i}>Complément envoyé · {message}</p>)}
                {r.status === "needs_info" && <form onSubmit={async event => {
                  event.preventDefault();
                  const message = new FormData(event.currentTarget).get("supplement");
                  setBusy(true);
                  setError("");
                  try { await api.supplement(r.id, message); await load(); }
                  catch (err) { setError(err.message); }
                  finally { setBusy(false); }
                }}>
                  <label>Informations complémentaires<textarea name="supplement" required minLength={3} maxLength={2500} /></label>
                  <button disabled={busy}>Renvoyer au consultant</button>
                </form>}
              </article>
            ))}
          </>
        )}

        {tab === "new" && (
          <form className="application-form" onSubmit={submit}>
            <aside className="application-rail" aria-label="Progression du dossier">
            <h2>Nouvelle demande</h2>
            <ol className="application-steps" aria-label="Étapes du dossier">
              {stages.map(([label], index) => (
                <li key={label} aria-current={index === step ? "step" : undefined} data-complete={index < step || undefined}>
                  <span aria-hidden="true">{index < step ? "✓" : index + 1}</span>{label}
                </li>
              ))}
            </ol>
            </aside>
            <div className="application-content">
            <header className="application-stage">
              <p>Étape {step + 1} sur {stages.length}</p>
              <h3 ref={stageTitle} tabIndex={-1}>{stages[step][0]}</h3>
              {step > 0 && <p>{MOTIVES[f.motive]} · {COUNTRIES[f.destination]}</p>}
              {(step === 0 || stepFields.some(key => required.includes(key))) && <p>Les champs marqués <span className="required-mark">*</span> sont obligatoires.</p>}
            </header>
            {step === 0 && <>
            <div className="grid2">
              <label>Motif
                <select value={f.motive} onChange={set("motive")}>{Object.entries(MOTIVES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              </label>
              <label>Pays de destination
                <select value={f.destination} onChange={set("destination")}>
                  <option value="ZZ">{COUNTRIES.ZZ}</option>
                  {countryOptions.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
                </select>
              </label>
            </div>
            {f.destination === "ZZ" && <button type="button" className="link" onClick={() => setTab("orientation")}>
              {orientation ? "Modifier mes préférences de destination" : "Indiquer mes préférences au chatbot"}
            </button>}
            <label><FieldTitle label="Votre projet" required={required.includes("project_description")} /><textarea required={required.includes("project_description")} value={f.project_description} onChange={set("project_description")} maxLength={2500} rows={5}
              placeholder="Pourquoi ce départ, quel objectif et quelles démarches avez-vous déjà entreprises ?" /></label>
            </>}
            {step === 0 && saved && Object.keys(saved.values).length === 0 && <p className="hint">
              Pour ne pas répéter les mêmes réponses à chaque demande, <button type="button" className="link" onClick={() => setTab("profile")}>remplissez d’abord votre profil</button>.
            </p>}
            {fromProfile.length > 0 && <p className="prefilled-note">
              Repris de votre profil : {fromProfile.map(key => fields[key].toLowerCase()).join(", ")}. Vérifiez et corrigez si besoin.
            </p>}
            {stepFields.length > 0 && <div className="grid2">
              {stepFields.filter(key => fields[key]).map(key => (
                <ApplicationField key={key} name={key} label={fields[key]} value={details[key] ?? ""} required={required.includes(key)}
                  onChange={value => setDetails(current => ({ ...current, [key]: value }))} />
              ))}
            </div>}
            {step === 2 && ca && (
              <fieldset className="application-section">
              <legend>Permis d’études au Canada</legend>
              <div className="grid2">
                <label>Niveau d'études visé
                  <select value={f.level_of_study} onChange={set("level_of_study")}>
                    <option value="">Non précisé</option>
                    {Object.entries(LEVELS).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                  </select>
                </label>
                <label>Lettre d'acceptation obtenue ?
                  <select value={f.has_letter_of_acceptance} onChange={set("has_letter_of_acceptance")}>
                    <option value="">Je ne sais pas</option><option value="yes">Oui</option><option value="no">Non</option>
                  </select>
                </label>
                <label>Province de destination
                  <select value={f.destination_province} onChange={set("destination_province")}>
                    <option value="">Non précisée</option>
                    {Object.entries(PROVINCES).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                  </select>
                </label>
                <DateField label="Date de dépôt prévue" value={f.application_date} onChange={set("application_date")} />
              </div>
              </fieldset>
            )}
            {step === 2 && pathway && <PathwayCriteria pathway={pathway} answers={answers}
              onChange={(key, value) => setCriteria(current => ({ ...current, [key]: value }))} />}
            {step === 2 && passportExpiry && answers.passport_expiry === passportExpiry
              && pathway?.questions.some(item => item.key === "passport_expiry") && <p className="prefilled-note">
              Date d’expiration du passeport reprise de votre profil. Vérifiez et corrigez si besoin.
            </p>}
            {step === 2 && !pathway && !ca && f.destination !== "ZZ" && <p className="hint">
              Aucun critère automatique pour ce parcours. Votre demande peut être envoyée, le consultant vérifiera les règles officielles.
            </p>}
            {step === 3 && ca && (
              <fieldset className="application-section">
                <legend>Budget du permis d’études</legend>
                <div className="grid2">
                  <label>Personnes concernées (vous inclus)<input type="number" min="1" step="1" inputMode="numeric" value={f.family_size} onChange={set("family_size")} /></label>
                  {Object.entries(CANADIAN_COSTS).map(([key, label]) => <MoneyField key={key} label={label} value={f[key]} onChange={set(key)} />)}
                </div>
              </fieldset>
            )}
            {step === 4 && <>
            {interview && <p className="hint">Les réponses de votre entretien seront jointes au dossier.</p>}
            <details className="application-recap" open>
              <summary>Récapitulatif des réponses</summary>
              <dl className="facts-list">
                <div><dt>Motif et destination</dt><dd>{MOTIVES[f.motive]} · {COUNTRIES[f.destination]}</dd></div>
                {f.project_description && <div><dt>Votre projet</dt><dd>{f.project_description}</dd></div>}
                {recapDetails.map(([key, label, value]) => <div key={key}><dt>{label}</dt><dd>{value}</dd></div>)}
                {pathway && criteriaRecap(pathway, answers).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
                {ca && [
                  ["Niveau d’études", LEVELS[f.level_of_study]],
                  ["Lettre d’acceptation", f.has_letter_of_acceptance && (tri(f.has_letter_of_acceptance) ? "Oui" : "Non")],
                  ["Province", PROVINCES[f.destination_province]],
                  ["Personnes concernées", f.family_size],
                  ["Date de dépôt prévue", f.application_date],
                  ...Object.entries(CANADIAN_COSTS).map(([key, label]) => [label, f[key] && `${f[key]} CAD`]),
                ].filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
              </dl>
            </details>
            <fieldset className="application-section">
              <legend>Documents de mon profil</legend>
              {saved?.documents.length
                ? <>
                  <p className="muted">Les documents cochés seront joints à cette demande.</p>
                  {saved.documents.map(item => <label key={item.id} className="check-row">
                    <input type="checkbox" checked={!excluded.includes(item.id)} onChange={event => setExcluded(event.target.checked
                      ? excluded.filter(id => id !== item.id) : [...excluded, item.id])} />
                    <span>{item.label} · {item.filename}</span>
                  </label>)}
                </>
                : <p>Aucun document dans votre profil. <button type="button" className="link" onClick={() => setTab("profile")}>Ajouter mes documents</button></p>}
            </fieldset>
            {newAnswers.length > 0 && <label className="check-row">
              <input type="checkbox" checked={keepAnswers} onChange={event => setKeepAnswers(event.target.checked)} />
              <span>Garder dans mon profil pour mes prochaines demandes : {newAnswers.map(([, label]) => label.toLowerCase()).join(", ")}</span>
            </label>}
            {ca && <fieldset className="application-section application-documents">
              <legend>Analyser mes documents · {pieces.length}/6</legend>
              <p>PDF, TXT, PNG ou JPEG · 2 Mio par fichier · 10 pages par PDF. Chaque original analysé sera joint à la demande.
                Vérifiez les données avant l’envoi.</p>
              <label>Type des prochains fichiers
                <select value={documentKind} onChange={event => setDocumentKind(event.target.value)} disabled={reading || busy}>
                  <option value="auto">Détection automatique · lot mixte</option>
                  <option value="acceptance">Lettre d’acceptation</option><option value="transcript">Relevé de notes</option>
                  <option value="financial">Justificatif financier</option>
                </select>
              </label>
              {documentKind !== "auto" && <p><a href={`/dossier/specimens/${documentKind}?format=pdf`}>Télécharger un exemple PDF</a></p>}
              <label>Choisir un ou plusieurs documents
                <input type="file" multiple accept=".pdf,.txt,.png,.jpg,.jpeg" disabled={reading || busy || pieces.length >= 6}
                  onChange={event => { const files = Array.from(event.target.files); event.target.value = ""; readFiles(files); }} />
              </label>
              {readable.map(item => <button key={item.id} type="button" disabled={reading || busy}
                onClick={() => readFiles([item], item.id)}>Lire « {item.filename} » de mon profil</button>)}
              {reading && <p role="status">Lecture des documents en cours…</p>}
              {pieces.map(({ file, result }, i) => <fieldset key={result.document_id} disabled={busy || reading}>
                <legend>{file.name} · {{ acceptance: "Admission", transcript: "Relevé", financial: "Finances" }[result.document_type]}</legend>
                <p>{result.fields.filter(f => f.value?.trim()).length} champs renseignés sur {result.fields.length}</p>
                <div className="grid2">{result.fields.map((field, j) => <label key={field.field_name}>
                  {pieceLabels[field.field_name]}{field.page ? ` · page ${field.page}` : ""}{!field.value?.trim() && " · à compléter"}
                  <input value={field.value ?? ""} maxLength={160} onChange={event => {
                    const value = event.target.value;
                    setPieces(prev => prev.map((p, n) => n !== i ? p : { ...p, result: { ...p.result,
                      fields: p.result.fields.map((f, m) => m === j ? { ...f, value } : f) } }));
                  }} />
                </label>)}</div>
                <button type="button" onClick={() => setPieces(prev => prev.filter((_, n) => n !== i))}>Retirer de l’analyse</button>
              </fieldset>)}
            </fieldset>}
            <label>Numéro de passeport <small>facultatif, vous pouvez l'ajouter plus tard</small>
              <input value={f.passport} onChange={set("passport")} placeholder={user.has_passport ? "Déjà enregistré" : ""} />
            </label>
            </>}
            {error && <p className="error" role="alert">{error}</p>}
            <div className="row application-actions">
              {step > 0 && <button type="button" disabled={busy || reading} onClick={() => { setError(""); setStep(step - 1); }}>Précédent</button>}
              <button className="primary" disabled={busy || reading || !formOptions}>
                {busy ? "Envoi…" : step < stages.length - 1 ? "Continuer" : "Envoyer au consultant"}
              </button>
            </div>
            </div>
          </form>
        )}

        <div hidden={tab !== "profile"}>
          <Profile user={user} onUser={onUser} profile={saved} onProfile={setSaved} />
        </div>
      </section>
    </div>
  );
}
