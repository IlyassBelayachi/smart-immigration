import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import { MOTIVES, ZONES } from "./labels.js";

const TASK_STATUS = {
  waiting_for_human: ["En attente du consultant", "awaiting_review"],
  draft_ready: ["Réponse validée", "approved"],
  completed_without_answer: ["Traitée par le consultant", "approved"],
  rejected_by_human: ["Réponse écartée", "rejected"],
};
const SENT_AT = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });

function TaskTitle({ task }) {
  const [label, tone] = TASK_STATUS[task.status];
  return <>
    <h3>{task.question || "Dossier à relire"} <span className={"status s-" + tone}>{label}</span></h3>
    <p className="muted">{[ZONES[task.country] || task.country, MOTIVES[task.pathway], SENT_AT.format(new Date(task.created_at))].filter(Boolean).join(" · ")}</p>
  </>;
}

export function AiNotice({ model }) {
  return <p className="hint">Réponse rédigée en français par une IA ({model}) à partir des sources citées. Seul le texte officiel fait foi.</p>;
}

function Answer({ content }) {
  if (!content?.answer) return null;
  return <>
    <p style={{ whiteSpace: "pre-wrap" }}>{content.answer}</p>
    {content.written_by && <AiNotice model={content.written_by} />}
    <ul>{content.sources.map((source, i) => <li key={i}><a href={source.url} target="_blank" rel="noreferrer">{source.title}</a></li>)}</ul>
  </>;
}

/** Candidat : suivi des questions envoyées à un consultant. */
export function SentQuestions({ tasks }) {
  if (!tasks.length) return null;
  return (
    <section style={{ marginTop: "2rem" }}>
      <h2>Mes questions envoyées</h2>
      {tasks.map(task => (
        <article key={task.task_id} className="req">
          <TaskTitle task={task} />
          <Answer content={task.report} />
          {task.report?.human?.note && <p className="decision"><strong>Consultant :</strong> {task.report.human.note}</p>}
        </article>
      ))}
    </section>
  );
}

/** Consultant : les questions que les agents n'ont pas pu régler seuls. */
export function QuestionsToReview({ tasks, onDecided }) {
  const [notes, setNotes] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const decide = async (id, approved) => {
    setError("");
    setBusy(true);
    try {
      await api.resumeOrchestration(id, approved, notes[id] || "");
    } catch (err) {
      setError(err.message);
    } finally {
      await onDecided();
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <p className="muted">Quand l’assistant n’a pas de réponse sûre, le candidat peut vous envoyer sa question. Elle arrive ici, et votre message lui sera affiché.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {tasks.length === 0 && <p className="empty">Aucune question en attente.</p>}
      {tasks.map(task => (
        <article key={task.task_id} className="req">
          <TaskTitle task={task} />
          <h4>Pourquoi les agents se sont arrêtés</h4>
          <ul>{task.waiting.why.map(reason => <li key={reason}>{reason}</li>)}</ul>
          {task.proposal?.answer ? <><h4>Réponse proposée, à vérifier</h4><Answer content={task.proposal} /></>
            : <p>Aucune réponse automatique à valider.</p>}
          <div className="decide">
            <label>Votre message au candidat
              <textarea rows="2" maxLength={500} value={notes[task.task_id] || ""}
                onChange={event => setNotes({ ...notes, [task.task_id]: event.target.value })} />
            </label>
            <div className="row">
              <button className="primary" disabled={busy} onClick={() => decide(task.task_id, true)}>
                {task.proposal?.answer ? "Valider la réponse" : "Envoyer le message"}
              </button>
              {task.proposal?.answer && <button className="danger" disabled={busy} onClick={() => decide(task.task_id, false)}>Écarter la réponse</button>}
            </div>
          </div>
        </article>
      ))}
    </section>
  );
}

export function useOrchestrations(enabled = true) {
  const [tasks, setTasks] = useState([]);
  const [error, setError] = useState("");
  const reload = () => api.orchestrations().then(list => { setTasks(list); setError(""); }).catch(err => setError(err.message));
  useEffect(() => { if (enabled) reload(); }, [enabled]);
  return { tasks, error, reload };
}
