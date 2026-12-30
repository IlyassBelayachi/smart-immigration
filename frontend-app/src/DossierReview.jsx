import React, { useState } from "react";
import { api } from "./api.js";
import PathwayCriteria, { criteriaPayload, rawAnswer } from "./PathwayCriteria.jsx";
import Recommendation from "./Recommendation.jsx";

const FIELD_LABELS = {
  candidate_name: "Nom du candidat", institution: "Établissement", program: "Programme", start_date: "Date de début",
  end_date: "Date de fin", study_period: "Période d’études", account_holder: "Titulaire", amount: "Montant",
  currency: "Devise", issue_date: "Date d’émission",
};

function Report({ dossier, open = false }) {
  const { results } = dossier.assessment;
  return <>
    {dossier.unproven?.length > 0 && <>
      <p>À prouver, aucun document de ce type n’est joint :</p>
      <ul>{dossier.unproven.map(message => <li key={message}>{message}</li>)}</ul>
    </>}
    {dossier.contradictions?.map(c => <p key={c.message} className="error">{c.message}</p>)}
    {dossier.pending_fields > 0 && <p className="hint">Champs encore à confirmer : {dossier.pending_fields}</p>}
    {dossier.funds_from_documents_cad != null && <p>Fonds repris du justificatif confirmé : {dossier.funds_from_documents_cad} CAD</p>}
    <details open={open}>
      <summary>Résultat des critères</summary>
      <Recommendation rec={{ summary: "Résultat des règles, à examiner par le consultant.", results }} />
    </details>
  </>;
}

/** Consultant : les agents relisent la demande, le consultant confirme ou corrige, puis les critères sont recalculés.
 *  Canada–Études : champs lus dans le PDF original. Autres parcours : réponses déclarées par le candidat. */
export default function DossierReview({ request, task, closed, onChange }) {
  const [values, setValues] = useState({});
  const [answers, setAnswers] = useState({}); // réponses corrigées par le consultant
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async action => {
    setError("");
    setBusy(true);
    try {
      await action();
      setValues({});
      setAnswers({});
      setNote("");
      await onChange();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const waiting = task?.status === "waiting_for_human";
  const fields = waiting ? task.proposal.documents.flatMap(d => d.fields) : [];
  const criteria = waiting ? task.proposal.criteria : [];
  const form = { title: "Réponses déclarées", questions: criteria.map(item => ({ ...item, derived: false })) };
  const currentAnswers = { ...Object.fromEntries(criteria.map(item => [item.key, rawAnswer(item.value)])), ...answers };
  const keyOf = f => f.document_id + ":" + f.field_name;
  const valueOf = field => values[keyOf(field)] ?? field.value ?? "";
  const declared = request.profile?.extracted_documents ?? [request.profile?.extracted_document];
  const decide = approved => run(() => api.resumeOrchestration(task.task_id, approved, note,
    approved ? fields.map(f => ({ document_id: f.document_id, field_name: f.field_name, value: valueOf(f) })) : [],
    approved && criteria.length ? criteriaPayload(form, currentAnswers) : undefined));

  return (
    <section>
      <h4>Relecture par les agents</h4>
      {error && <p className="error" role="alert">{error}</p>}
      {waiting && <div className="decide">
        <ul>{task.waiting.why.filter(reason => !task.proposal.dossier?.unproven?.includes(reason)).map(reason => <li key={reason}>{reason}</li>)}</ul>
        {task.proposal.documents.map((doc, i) => <fieldset key={doc.document_id}>
          <legend>{request.original_pdf?.filename ?? request.documents[i]?.filename ?? ("Pièce " + (i + 1))}</legend>
          <div className="grid2">{doc.fields.map(field => {
            const candidate = declared[i]?.fields.find(f => f.field_name === field.field_name)?.value;
            return <label key={keyOf(field)}>{FIELD_LABELS[field.field_name] ?? field.field_name}{field.page ? ` · page ${field.page}` : ""}
              <input value={valueOf(field)} maxLength={160} onChange={event => setValues({ ...values, [keyOf(field)]: event.target.value })} />
              {candidate && candidate !== field.value && <small>Le candidat a indiqué : {candidate}</small>}
            </label>;
          })}</div>
        </fieldset>)}
        {task.proposal.dossier && <Report dossier={task.proposal.dossier} />}
        {criteria.length > 0 && <PathwayCriteria pathway={form} answers={currentAnswers}
          hint="Comparez avec les documents joints, corrigez si besoin, puis relancez le calcul. Une réponse vidée redevient « information manquante »."
          onChange={(key, value) => setAnswers(current => ({ ...current, [key]: value }))} />}
        <label>Note de relecture
          <textarea rows="2" maxLength={500} value={note} onChange={event => setNote(event.target.value)} />
        </label>
        <div className="row">
          <button type="button" className="primary" disabled={busy} onClick={() => decide(true)}>
            {fields.length ? "Confirmer les champs et recalculer" : criteria.length ? "Confirmer les réponses et recalculer" : "Valider la relecture"}
          </button>
          <button type="button" className="danger" disabled={busy} onClick={() => decide(false)}>Écarter cette lecture</button>
        </div>
      </div>}
      {task && !waiting && <>
        <p>{task.status === "rejected_by_human" ? "Lecture écartée" : "Relecture terminée"} · {task.report.human.note}</p>
        {task.status !== "rejected_by_human" && task.report.dossier && <Report dossier={task.report.dossier} open />}
      </>}
      {!waiting && !closed && <button type="button" disabled={busy} onClick={() => run(() => api.reviewRequest(request.id))}>
        {busy ? "Lecture en cours…" : task ? "Relancer les agents" : "Lancer les agents sur ce dossier"}
      </button>}
    </section>
  );
}
