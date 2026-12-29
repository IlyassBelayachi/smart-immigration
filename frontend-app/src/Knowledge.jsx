import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { MOTIVES, ZONES } from "./labels.js";
import { AiNotice, SentQuestions, useOrchestrations } from "./QuestionReview.jsx";
import "./chat.css";

const AI_STATUS = {
  ready: model => `IA activée (${model}) : écrivez en français, comme dans une discussion.`,
  off: () => "IA désactivée : écrivez en français, les réponses seront des passages officiels enregistrés, en anglais.",
  unreachable: () => "IA indisponible : Ollama ne répond pas. Écrivez en français, les réponses seront des passages officiels enregistrés, en anglais.",
  model_missing: model => `IA indisponible : le modèle ${model} n’est pas téléchargé dans Ollama. Écrivez en français, les réponses seront des passages officiels enregistrés, en anglais.`,
};
const MAX_HISTORY = 8;
const sourceDate = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });
const WELCOME = {
  id: 0, kind: "chat", choices: [], suggestions: [],
  text: "Bonjour ! Posez-moi vos questions sur les visas et les séjours : documents, frais, délais, études, travail, famille. "
    + "Je réponds à partir de pages officielles et je vous donne le lien.",
};

function Sources({ evidence }) {
  return <details className="chat-sources">
    <summary>{evidence.length > 1 ? `${evidence.length} sources officielles` : "Source officielle"}</summary>
    <ol>{evidence.map((source, index) => <li key={source.chunk_id ?? index}>
      {source.excerpt && <p>{source.excerpt}</p>}
      <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
      {source.section && <span> · {source.section}</span>}
      {source.retrieved_at && <small>Lue le {sourceDate.format(new Date(source.retrieved_at))}</small>}
    </li>)}</ol>
  </details>;
}

/** Ce que l'utilisateur doit savoir sur l'origine et la fiabilité de ce message. */
function Notices({ message }) {
  const llm = message.response?.retrieval?.llm;
  if (message.kind === "chat") {
    return message.by_ai ? <p className="hint">Réponse générale de l’IA, sans source officielle.</p> : null;
  }
  return <>
    {message.kind === "answer" && message.verdict.status === "ok" && <p className="hint">Sources vérifiées par le Contrôleur.</p>}
    {message.verdict?.status === "review" && <p className="hint">Vérification humaine recommandée avant d’utiliser cette réponse.</p>}
    {message.verdict?.reasons.length > 0 && <ul>{message.verdict.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
    {message.kind === "answer" && llm?.status === "written" && <AiNotice model={llm.model} />}
    {message.kind === "answer" && llm?.status !== "written" && <p className="hint">Passage enregistré en anglais à partir de la page officielle. Seul le texte de la page fait foi.</p>}
    {llm?.status === "written" && llm.problems.length > 0 && <p className="hint">Le Contrôleur a retiré une partie du texte de l’IA. Lisez l’extrait officiel dans la source : il peut contenir une condition importante.</p>}
    {llm?.status === "rejected" && <p className="hint">Le texte rédigé par l’IA n’a pas passé le contrôle. Voici l’extrait officiel à la place.</p>}
    {llm?.status === "unavailable" && <p className="hint">L’IA n’a pas répondu (arrêtée ou trop lente). La recherche a été faite sans elle.</p>}
  </>;
}

export default function Knowledge({ suggestedCountry, embedded = false, canEscalate = false }) {
  const [countries, setCountries] = useState(null);
  const [pathways, setPathways] = useState({});
  const [ai, setAi] = useState(null);
  const [pathway, setPathway] = useState("");
  const [country, setCountry] = useState("");
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState([WELCOME]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState({});
  const log = useRef(null);
  const input = useRef(null);
  const nextId = useRef(1);
  const { tasks, error: tasksError, reload } = useOrchestrations(canEscalate);

  useEffect(() => {
    let active = true;
    api.knowledgeHealth().then(data => {
      if (!active) return;
      const available = data.countries ?? [];
      setCountries(available);
      setPathways(data.pathways ?? {});
      setAi({ status: data.llm_status, model: data.llm });
      if (available.includes(suggestedCountry)) {
        setCountry(suggestedCountry);
        setPathway("");
      }
    })
      .catch(() => {
        if (active) setError("La liste des pays est indisponible. Revenez à votre espace puis rouvrez cet écran pour réessayer.");
      });
    return () => { active = false; };
  }, [suggestedCountry]);

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages, busy]);

  async function send(text, zone = country) {
    const message = text.trim();
    if (!message || busy) return;
    const history = messages.filter(m => m.user).slice(-MAX_HISTORY)
      .map(m => ({ user: m.user, reply: m.text.slice(0, 6000), question: m.question }));
    const id = nextId.current++;
    setMessages(current => [...current, { id: `u${id}`, kind: "user", text: message }]);
    setDraft("");
    setError("");
    setBusy(true);
    try {
      const reply = await api.chat(message, zone, zone === country ? pathway : "", history);
      setMessages(current => [...current, { ...reply, id, user: message }]);
      if (reply.country && reply.country !== country) {
        setCountry(reply.country);
        setPathway("");
      }
    } catch (err) {
      // Le message non traité revient dans le champ : rien à retaper.
      setMessages(current => current.filter(m => m.id !== `u${id}`));
      setDraft(message);
      setError(err.message);
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  }

  async function escalate(message) {
    setBusy(true);
    setError("");
    try {
      await api.askConsultant(message.question || message.user, message.country, "");
      setSent(current => ({ ...current, [message.id]: true }));
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function restart() {
    setMessages([WELCOME]);
    setSent({});
    setDraft("");
    setError("");
    input.current?.focus();
  }

  const motives = (pathways[country] ?? []).filter(code => Object.hasOwn(MOTIVES, code));
  const last = messages[messages.length - 1];

  return (
    <section className={embedded ? undefined : "panel"}>
      <div className="chat-head">
        <h2>Questions sur les démarches</h2>
        {messages.length > 1 && <button type="button" className="link" disabled={busy} onClick={restart}>Nouvelle conversation</button>}
      </div>
      {AI_STATUS[ai?.status] && <p className="hint">{AI_STATUS[ai.status](ai.model)}</p>}
      <div className="chat-filters">
        <label>Pays ou zone
          <select value={country} onChange={event => { setCountry(event.target.value); setPathway(""); }} disabled={busy || !countries?.length}>
            <option value="">{countries ? "Je le dirai dans la discussion" : "Chargement des pays…"}</option>
            {countries?.map(code => <option key={code} value={code}>{ZONES[code] ?? code}</option>)}
          </select>
        </label>
        {motives.length > 0 && <label>Motif (facultatif)
          <select value={pathway} onChange={event => setPathway(event.target.value)} disabled={busy}>
            <option value="">Tous les motifs disponibles</option>
            {motives.map(code => <option key={code} value={code}>{MOTIVES[code]}</option>)}
          </select>
        </label>}
      </div>
      <div className="chat-log" ref={log} role="log" aria-live="polite" aria-label="Conversation" tabIndex={0}>
        {messages.map(message => message.kind === "user"
          ? <div key={message.id} className="bubble mine"><p>{message.text}</p></div>
          : <div key={message.id} className="bubble">
            <p>{message.text}</p>
            <Notices message={message} />
            {message.kind === "answer" && message.response.evidence.length > 0 && <Sources evidence={message.response.evidence} />}
            {canEscalate && message.country && message.verdict && !(message.kind === "answer" && message.verdict.status === "ok") && (sent[message.id]
              ? <p className="hint" role="status">Question envoyée à un consultant. Sa réponse s’affichera sous la discussion.</p>
              : <button type="button" disabled={busy} onClick={() => escalate(message)}>Demander à un consultant</button>)}
          </div>)}
        {busy && <div className="bubble typing" role="status">
          <span aria-hidden="true"><i /><i /><i /></span> {ai?.status === "ready" ? "Je cherche et je vérifie. Cela peut prendre une minute…" : "Je cherche…"}
        </div>}
      </div>
      {!busy && (last.choices?.length > 0 || last.suggestions?.length > 0) && <div className="chat-chips">
        {last.choices.map(code => <button key={code} type="button" onClick={() => send(ZONES[code] ?? code, code)}>{ZONES[code] ?? code}</button>)}
        {last.suggestions.map(text => <button key={text} type="button" onClick={() => send(text)}>{text}</button>)}
      </div>}
      {error && <p className="error" role="alert">{error}</p>}
      <form className="chat-form" onSubmit={event => { event.preventDefault(); send(draft); }}>
        <textarea ref={input} rows={2} value={draft} aria-label="Votre message" maxLength={1000}
          placeholder="Écrivez votre message…" onChange={event => setDraft(event.target.value)}
          onKeyDown={event => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              send(draft);
            }
          }} />
        <button className="primary" disabled={busy || !draft.trim()}>Envoyer</button>
      </form>
      {tasksError && <p className="error" role="alert">{tasksError}</p>}
      <SentQuestions tasks={tasks} />
    </section>
  );
}
