import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import "./appointments.css";

const day = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const shortDay = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "numeric", month: "short" });
const hour = (iso) => `${Number(iso.slice(11, 13))}h${iso.slice(14, 16) === "00" ? "" : iso.slice(14, 16)}`;
const when = (a) => `${day.format(new Date(a.starts_at))}, ${hour(a.starts_at)} à ${hour(a.ends_at)}`;
const midnight = (date) => new Date(`${date}T00:00:00`);

function shiftWeek(monday, weeks) {
  const [y, m, d] = monday.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + 7 * weeks)).toISOString().slice(0, 10);
}

export function CandidateAppointments() {
  const [week, setWeek] = useState(null);
  const [data, setData] = useState(null);
  const [mine, setMine] = useState(null);
  const [picked, setPicked] = useState("");
  const [topic, setTopic] = useState("");
  const [card, setCard] = useState("test_accepted");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => Promise.all([api.appointmentSlots(week), api.myAppointments()])
    .then(([slots, appointments]) => { setData(slots); setMine(appointments); });
  useEffect(() => { setPicked(""); load().catch((e) => setError(e.message)); }, [week]);

  // Recharge aussi après un refus : le créneau vient peut-être d'être pris par quelqu'un d'autre.
  const act = async (action) => {
    setBusy(true);
    setError("");
    try { await action(); setPicked(""); } catch (err) { setError(err.message); }
    await load().catch((e) => setError(e.message));
    setBusy(false);
  };

  if (!data || !mine) return error ? <p className="error" role="alert">{error}</p> : <p role="status">Chargement…</p>;
  const now = new Date();
  const next = mine.find((a) => a.status !== "cancelled" && new Date(a.starts_at) > now);
  const past = mine.filter((a) => a !== next);
  const refundable = next && new Date(next.refund_until) >= now;

  return (
    <>
      <h2>Rendez-vous avec un consultant</h2>
      <p className="muted">Une heure, du lundi au vendredi, entre 8h et 16h. Tarif : {data.fee_mad} DH, à payer en ligne pour confirmer.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {next && <section className="appointment-card">
        <h3>{when(next)} <span className={"status" + (next.status === "confirmed" ? " s-approved" : "")}>{next.status === "confirmed" ? "Confirmé" : "À payer"}</span></h3>
        <p>{next.topic}</p>
        {next.status === "confirmed"
          ? <p className="muted">{next.amount_mad} DH payés (simulation) · référence {next.payment_ref}</p>
          : <form className="payment" onSubmit={(e) => { e.preventDefault(); act(() => api.payAppointment(next.id, card)); }}>
            <p>Payez avant <strong>{hour(next.hold_until)}</strong>, sinon le créneau redevient libre.</p>
            <p className="notice"><strong>Paiement de démonstration.</strong> Aucun argent n’est débité et aucun numéro de carte n’est demandé.</p>
            <label>Carte de test
              <select value={card} onChange={(e) => setCard(e.target.value)}>
                <option value="test_accepted">Carte acceptée</option>
                <option value="test_refused">Carte refusée</option>
              </select>
            </label>
            <button className="primary" disabled={busy}>{busy ? "Paiement…" : `Payer ${next.amount_mad} DH`}</button>
          </form>}
        <div className="row">
          <button className="danger" disabled={busy} onClick={() => act(() => api.cancelAppointment(next.id))}>Annuler ce rendez-vous</button>
        </div>
        {next.status === "confirmed" && <p className="hint">{refundable
          ? `Remboursé si vous annulez avant le ${day.format(new Date(next.refund_until))} à ${hour(next.refund_until)}.`
          : "Il reste moins de 24 heures : une annulation de votre part n’est plus remboursée."}</p>}
      </section>}
      {!next && <>
        <div className="week-nav">
          <button disabled={busy || midnight(data.week) <= now} onClick={() => setWeek(shiftWeek(data.week, -1))}>Semaine précédente</button>
          <strong>Semaine du {shortDay.format(midnight(data.week))}</strong>
          <button disabled={busy || shiftWeek(data.week, 1) > data.last_day} onClick={() => setWeek(shiftWeek(data.week, 1))}>Semaine suivante</button>
        </div>
        <div className="week">
          {data.days.map((d) => <section key={d.date} aria-label={day.format(midnight(d.date))}>
            <h3>{shortDay.format(midnight(d.date))}</h3>
            {d.slots.map((s) => <button key={s.starts_at} disabled={!s.available || busy} aria-pressed={picked === s.starts_at}
              aria-label={`${hour(s.starts_at)}${s.available ? "" : ", indisponible"}`} onClick={() => setPicked(s.starts_at)}>{hour(s.starts_at)}</button>)}
          </section>)}
        </div>
        <p className="hint">Les heures grisées et barrées sont passées ou déjà réservées.</p>
        {picked && <form onSubmit={(e) => { e.preventDefault(); act(() => api.bookAppointment(picked, topic)); }}>
          <label>Sujet du rendez-vous du {day.format(new Date(picked))} à {hour(picked)}
            <input value={topic} onChange={(e) => setTopic(e.target.value)} required minLength={3} maxLength={300} placeholder="Exemple : visa étudiant pour la France" />
          </label>
          <button className="primary" disabled={busy}>Réserver et passer au paiement ({data.fee_mad} DH)</button>
          <p className="hint">Remboursé si le consultant annule, ou si vous annulez au moins 24 heures avant.</p>
        </form>}
      </>}
      {past.length > 0 && <details className="appointment-history">
        <summary>Historique ({past.length})</summary>
        <ul>{past.map((a) => <li key={a.id}>{when(a)} · {a.status === "cancelled"
          ? `annulé${{ consultant: " par le consultant", candidate: " par vous" }[a.cancelled_by] ?? ""}${a.cancel_reason ? ` : ${a.cancel_reason}` : ""}${a.refunded ? ` · ${a.amount_mad} DH remboursés (simulation)` : ""}`
          : "terminé"}</li>)}</ul>
      </details>}
    </>
  );
}

export function ConsultantAppointments() {
  const [items, setItems] = useState(null);
  const [cancelling, setCancelling] = useState(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const load = () => api.consultantAppointments().then(setItems).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const cancel = async (event) => {
    event.preventDefault();
    setError("");
    try {
      await api.cancelAsConsultant(cancelling, reason);
      setCancelling(null);
      setReason("");
    } catch (err) { setError(err.message); }
    await load();
  };

  return (
    <section className="panel">
      <h2>Rendez-vous à venir</h2>
      <p className="muted">Seuls les rendez-vous payés apparaissent ici. Le paiement est simulé.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {items?.length === 0 && <p className="empty">Aucun rendez-vous à venir.</p>}
      {items?.map((a) => <article key={a.id} className="req">
        <h3>{when(a)} <span className="status s-approved">{a.amount_mad} DH payés</span></h3>
        <p><strong>{a.candidate.full_name}</strong> · {a.candidate.email}<br />{a.topic}</p>
        {cancelling === a.id
          ? <form className="decide" onSubmit={cancel}>
            <label>Motif de l’annulation, visible par le candidat
              <input value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} maxLength={300} />
            </label>
            <div className="row">
              <button className="danger">Annuler et rembourser</button>
              <button type="button" onClick={() => setCancelling(null)}>Garder le rendez-vous</button>
            </div>
          </form>
          : new Date(a.starts_at) > new Date() && <button onClick={() => { setCancelling(a.id); setReason(""); }}>Annuler ce rendez-vous</button>}
      </article>)}
    </section>
  );
}
