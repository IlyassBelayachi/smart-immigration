import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { COUNTRIES, MOTIVES, STATUS } from "./labels.js";
import Recommendation from "./Recommendation.jsx";
import { ConsultantAppointments } from "./Appointments.jsx";
import Compatibility from "./Compatibility.jsx";
import Dashboard from "./Dashboard.jsx";
import DossierReview from "./DossierReview.jsx";
import { QuestionsToReview, useOrchestrations } from "./QuestionReview.jsx";
import StatusTrack from "./StatusTrack.jsx";
import { useEnter } from "./usePanelMotion.js";

const FILTERS = [["awaiting_review", "À examiner"], ["needs_info", "Complément demandé"], ["approved", "Approuvées"], ["rejected", "Refusées"], ["all", "Toutes"]];

export default function Consultant() {
  const root = useRef(null);
  const [filter, setFilter] = useState("awaiting_review");
  const [view, setView] = useState("requests");
  const { tasks, error: tasksError, reload } = useOrchestrations();
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [reasons, setReasons] = useState({});

  const load = () => api.consultantRequests().then(setItems).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  useEnter(root, ".counts > *");

  const decide = async (id, decision) => {
    setError("");
    try {
      await api.decide(id, { decision, reason: reasons[id] || "" });
      setReasons({ ...reasons, [id]: "" });
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const count = (k) => (k === "all" ? items.length : items.filter((r) => r.status === k).length);
  const waiting = tasks.filter((t) => t.status === "waiting_for_human" && !t.request_id);
  const shown = items.filter((r) => filter === "all" || r.status === filter);

  return (
    <div ref={root} className="consultant">
      <h1>Demandes d'immigration</h1>
      <p className="muted">Les comptes sont vérifiés automatiquement. Ici, vous examinez les demandes et vous décidez.</p>
      <nav className="subnav" role="tablist">
        {[["requests", "Demandes"], ["questions", `Questions à valider${waiting.length ? ` (${waiting.length})` : ""}`], ["appointments", "Rendez-vous"], ["stats", "Tableau de bord"]].map(([k, v]) => (
          <button key={k} role="tab" aria-selected={view === k} className={view === k ? "on" : ""} onClick={() => { setView(k); reload(); }}>{v}</button>
        ))}
      </nav>
      {tasksError && <p className="error" role="alert">{tasksError}</p>}
      {view === "questions" && <QuestionsToReview tasks={waiting} onDecided={reload} />}
      {view === "appointments" && <ConsultantAppointments />}
      {view === "stats" && <Dashboard />}
      <div hidden={view !== "requests"}>
      <div className="counts" role="tablist">
        {FILTERS.map(([k, v]) => (
          <button key={k} role="tab" aria-selected={filter === k} className={"count-card" + (filter === k ? " on" : "")} onClick={() => setFilter(k)}>
            <strong>{count(k)}</strong><span>{v}</span>
          </button>
        ))}
      </div>
      <section className="panel">
        {error && <p className="error" role="alert">{error}</p>}
        {shown.length === 0 && <p className="empty">Aucune demande dans cette liste.</p>}
        {shown.map((r) => {
          const closed = r.status === "approved" || r.status === "rejected";
          return (
            <article key={r.id} className="req">
              <h3>Demande {r.id} · {MOTIVES[r.motive]} · {COUNTRIES[r.destination] || r.destination} <span className={"status s-" + r.status}>{STATUS[r.status]}</span></h3>
              <Compatibility score={r.compatibility} />
              <StatusTrack status={r.status} />
              {r.original_pdf && (
                <p><a href={api.originalPdfUrl(r.id)}>Télécharger le PDF original · {r.original_pdf.filename}</a></p>
              )}
              {r.documents.length > 0 && <>
                <h4>Documents joints par le candidat</h4>
                <ul>{r.documents.map(item => <li key={item.id}>
                  {item.label} · <a href={api.requestDocumentUrl(r.id, item.id)}>{item.filename}</a>
                </li>)}</ul>
              </>}
              {!r.recommendation?.provided_fields && typeof r.profile?.project_description === "string" && r.profile.project_description && <p>{r.profile.project_description}</p>}
              {(r.profile?.extracted_documents ?? [r.profile?.extracted_document]).map((doc, i) => doc && (
                <details key={doc.document_id}>
                  <summary>Champs transmis · {r.original_pdf?.filename ?? r.documents[i]?.filename}</summary>
                  <ul>{doc.fields.map((field, index) => field && (
                    <li key={index}>{String(field.field_name)} · {String(field.value ?? "À renseigner")}
                      {field.page ? ` · page ${field.page}` : ""}</li>
                  ))}</ul>
                </details>
              ))}
              {r.profile?.supplements?.map((message, i) => <p key={i}>Complément du candidat · {message}</p>)}
              {r.profile?.orientation_interview && (
                <details>
                  <summary>Entretien d’orientation</summary>
                  <dl className="facts-list">
                    {Object.entries(r.profile.orientation_interview).filter(([, answer]) => typeof answer === "string").map(([topic, answer]) => (
                      <div key={topic}><dt>{topic.charAt(0).toUpperCase() + topic.slice(1)}</dt><dd>{answer}</dd></div>
                    ))}
                  </dl>
                </details>
              )}
              <Recommendation rec={r.recommendation} />
              {r.recommendation?.coverage === "full" && (
                <DossierReview request={r} task={tasks.find((t) => t.request_id === r.id)} closed={closed} onChange={() => { reload(); load(); }} />
              )}
              {r.decisions.map((d, i) => <p key={i} className="decision">{STATUS[d.decision]}. {d.reason}</p>)}
              {!closed && (
                <div className="decide">
                  <label>Motif de votre décision
                    <textarea rows="2" value={reasons[r.id] || ""} onChange={(e) => setReasons({ ...reasons, [r.id]: e.target.value })} />
                  </label>
                  <div className="row">
                    <button className="primary" onClick={() => decide(r.id, "approved")}>Approuver</button>
                    <button onClick={() => decide(r.id, "needs_info")}>Demander un complément</button>
                    <button className="danger" onClick={() => decide(r.id, "rejected")}>Refuser</button>
                  </div>
                </div>
              )}
            </article>
          );
        })}
      </section>
      </div>
    </div>
  );
}
