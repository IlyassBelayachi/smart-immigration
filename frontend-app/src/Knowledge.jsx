import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import { MOTIVES, ZONES } from "./labels.js";
import { AiNotice, SentQuestions, useOrchestrations } from "./QuestionReview.jsx";

const AI_STATUS = {
  ready: model => `IA activée (${model}) : vous pouvez écrire en français.`,
  off: () => "IA désactivée : posez votre question en français, la réponse sera le passage enregistré, en anglais.",
  unreachable: () => "IA indisponible : Ollama ne répond pas. Posez votre question en français, la réponse sera le passage enregistré, en anglais.",
  model_missing: model => `IA indisponible : le modèle ${model} n’est pas téléchargé dans Ollama. Posez votre question en français, la réponse sera le passage enregistré, en anglais.`,
};
const sourceDate = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });

export default function Knowledge({ suggestedCountry, embedded = false, canEscalate = false }) {
  const [countries, setCountries] = useState(null);
  const [pathways, setPathways] = useState({});
  const [ai, setAi] = useState(null);
  const [pathway, setPathway] = useState("");
  const [country, setCountry] = useState("");
  const [question, setQuestion] = useState("");
  const [controlled, setControlled] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const { tasks, error: tasksError, reload } = useOrchestrations(canEscalate);

  useEffect(() => {
    let active = true;
    api.knowledgeHealth().then(data => {
      if (!active) return;
      const available = data.countries ?? [];
      setCountries(available);
      setPathways(data.pathways ?? {});
      setAi({ status: data.llm_status, model: data.llm });
      setCountry(available.includes(suggestedCountry) ? suggestedCountry : "");
    })
      .catch(() => {
        if (active) setError("La liste des pays est indisponible. Revenez à votre espace puis rouvrez cet écran pour réessayer.");
      });
    return () => { active = false; };
  }, [suggestedCountry]);

  async function submit(event) {
    event.preventDefault();
    const text = question.trim();
    if (!country || text.length < 3 || busy) return;
    setBusy(true);
    setError("");
    setControlled(null);
    setSent(false);
    try {
      setControlled(await api.askControlled(text, country, pathway));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  // On renvoie la question affichée, pas le texte du champ (il a pu changer depuis).
  async function escalate() {
    setBusy(true);
    setError("");
    try {
      await api.askConsultant(result.question, country, pathway);
      setSent(true);
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const result = controlled?.response;
  const verdict = controlled?.verdict;
  const blocked = verdict?.status === "blocked";
  const llm = result?.retrieval?.llm;
  const uncertain = result && !(result.answered && verdict.status === "ok");
  const motives = (pathways[country] ?? []).filter(code => Object.hasOwn(MOTIVES, code));

  return (
    <section className={embedded ? undefined : "panel"}>
      <h2>Questions sur les démarches</h2>
      {AI_STATUS[ai?.status] && <p className="hint">{AI_STATUS[ai.status](ai.model)}</p>}
      <form onSubmit={submit}>
        <div className="grid2">
        <label>Pays ou zone
          <select value={country} onChange={event => {
            setCountry(event.target.value);
            setPathway("");
            setControlled(null);
            setError("");
          }} required disabled={busy || !countries?.length}>
            <option value="">{countries ? "Choisir un pays ou une zone" : "Chargement des pays…"}</option>
            {countries?.map(code => <option key={code} value={code}>{ZONES[code] ?? code}</option>)}
          </select>
        </label>
        {motives.length > 0 && <label>Motif (facultatif)
          <select value={pathway} onChange={event => {
            setPathway(event.target.value);
            setControlled(null);
            setError("");
          }} disabled={busy}>
            <option value="">Tous les motifs disponibles</option>
            {motives.map(code => <option key={code} value={code}>{MOTIVES[code]}</option>)}
          </select>
        </label>}
        </div>
        <label>Votre question
          <textarea value={question} onChange={event => setQuestion(event.target.value)}
            placeholder="Quels justificatifs sont demandés pour un permis d’études ?" maxLength={1000} required disabled={busy} />
        </label>
        <button className="primary" disabled={busy || !country || question.trim().length < 3}>Rechercher dans les sources</button>
      </form>
      {busy && <p role="status">Recherche en cours… Cela peut prendre une minute quand l’IA rédige la réponse.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {result && <article className="req" aria-live="polite">
        <h3>{result.question}</h3>
        {blocked && <p className="error">Réponse bloquée par le Contrôleur. Une vérification humaine est nécessaire.</p>}
        {verdict.status === "review" && <p className="hint">Vérification humaine recommandée avant d’utiliser cette réponse.</p>}
        {verdict.status === "ok" && result.answered && <p className="hint">Sources vérifiées par le Contrôleur.</p>}
        {verdict.reasons.length > 0 && <ul>{verdict.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
        {!blocked && (result.answered
          ? <>
            <p style={{ whiteSpace: "pre-wrap" }}>{result.answer}</p>
            {llm?.status !== "written" && <p className="hint">Passage enregistré en anglais à partir de la page officielle. Seul le texte de la page, dans les sources ci-dessous, fait foi.</p>}
            {llm?.status === "written" && <AiNotice model={llm.model} />}
            {llm?.status === "written" && llm.problems.length > 0 && <p className="hint">Le Contrôleur a retiré une partie du texte de l’IA. Lisez l’extrait officiel ci-dessous : il peut contenir une condition importante.</p>}
            {llm?.status === "rejected" && <p className="hint">Le texte rédigé par l’IA n’a pas passé le contrôle. Voici l’extrait officiel à la place.</p>}
          </>
          : <p>{result.abstention_reason || "Les sources disponibles ne permettent pas de répondre à cette question."}</p>)}
        {llm?.status === "unavailable" && <p className="hint">L’IA n’a pas répondu (arrêtée ou trop lente). La recherche a été faite sans elle.</p>}
        {!blocked && result.evidence.length > 0 && <>
          <h4>Sources consultées</h4>
          <ol>{result.evidence.map((source, index) => <li key={source.chunk_id ?? index}>
            {source.excerpt && <p>{source.excerpt}</p>}
            <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
            {source.section && <span> · {source.section}</span>}
            {source.retrieved_at && <small>Lue le {sourceDate.format(new Date(source.retrieved_at))}</small>}
          </li>)}</ol>
        </>}
        {canEscalate && uncertain && (sent
          ? <p className="hint" role="status">Question envoyée à un consultant. Sa réponse s’affichera ci-dessous.</p>
          : <button type="button" disabled={busy} onClick={escalate}>Demander à un consultant</button>)}
      </article>}
      {tasksError && <p className="error" role="alert">{tasksError}</p>}
      <SentQuestions tasks={tasks} />
    </section>
  );
}
