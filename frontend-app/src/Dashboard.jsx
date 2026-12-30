import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import { COUNTRIES, MOTIVES, STATUS } from "./labels.js";
import "./dashboard.css";

const format = (options) => (key) => new Intl.DateTimeFormat("fr-FR", options).format(new Date(`${key}T00:00:00`));
const dayShort = format({ day: "numeric", month: "short" }), dayLong = format({ weekday: "long", day: "numeric", month: "long" });
const monthShort = format({ month: "short" }), monthLong = format({ month: "long", year: "numeric" });
const PERIODS = {
  by_day: ["Par jour", "30 derniers jours", dayShort, dayLong],
  by_month: ["Par mois", "12 derniers mois", (k) => monthShort(`${k}-01`), (k) => monthLong(`${k}-01`)],
  by_year: ["Par année", "toutes les années", (k) => k, (k) => `année ${k}`],
};
const plural = (n) => `${n} demande${n > 1 ? "s" : ""}`;

// Graduation ronde : 1, 2, 5, 10, 20, 50…
function niceStep(max) {
  const base = 10 ** Math.floor(Math.log10(max / 4 || 1));
  return Math.max(1, [1, 2, 5, 10].map((n) => n * base).find((n) => n * 4 >= max));
}

const Table = ({ head, rows }) => (
  <details className="chart-table"><summary>Voir les chiffres</summary>
    <table><thead><tr><th>{head}</th><th>Demandes</th></tr></thead>
      <tbody>{rows.map(([label, n]) => <tr key={label}><td>{label}</td><td>{n}</td></tr>)}</tbody></table>
  </details>
);

function Columns({ rows, short, long }) {
  const [active, setActive] = useState(null);
  const step = niceStep(Math.max(...rows.map((r) => r.count), 1));
  const top = step * Math.max(1, Math.ceil(Math.max(...rows.map((r) => r.count)) / step));
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const every = rows.length > 12 ? 5 : 1; // un repère sur cinq pour les jours, le dernier toujours affiché
  return (
    <div className="columns" role="group" aria-label="Nombre de demandes par période" onPointerLeave={() => setActive(null)}>
      {ticks.map((t) => <span key={t} className="tick" style={{ bottom: `${(100 * t) / top}%` }}><span>{t}</span></span>)}
      <div className="columns-plot">
        {rows.map((r, i) => (
          <div key={r.key} className="column" tabIndex={0} role="img" aria-label={`${long(r.key)} : ${plural(r.count)}`}
            onPointerEnter={() => setActive(i)} onFocus={() => setActive(i)} onBlur={() => setActive(null)}>
            <span className="column-bar" style={{ height: `${(100 * r.count) / top}%` }} />
            {(rows.length - 1 - i) % every === 0 && <span className="column-label" aria-hidden="true">{short(r.key)}</span>}
          </div>
        ))}
        {active !== null && rows[active] && <div className="chart-tip" style={{ left: `${Math.min(88, Math.max(12, (100 * (active + 0.5)) / rows.length))}%` }}>
          <strong>{plural(rows[active].count)}</strong><span>{long(rows[active].key)}</span>
        </div>}
      </div>
    </div>
  );
}

function Bars({ title, head, rows, labels, total }) {
  const [active, setActive] = useState(null);
  const named = rows.map((r) => [labels[r.key] || r.key, r.count]);
  const shown = named.slice(0, 7);
  if (named.length > 7) shown.push([`Autres (${named.length - 7})`, named.slice(7).reduce((sum, [, n]) => sum + n, 0)]);
  const max = Math.max(...shown.map(([, n]) => n), 1);
  return (
    <section className="chart">
      <h3>{title}</h3>
      {shown.map(([label, n]) => {
        const share = `${Math.round((100 * n) / total)} % des demandes`;
        return <div key={label} className="bar-row" tabIndex={0} role="img" aria-label={`${label} : ${plural(n)}, ${share}`}
          onPointerEnter={() => setActive(label)} onPointerLeave={() => setActive(null)} onFocus={() => setActive(label)} onBlur={() => setActive(null)}>
          <span className="bar-name">{label}</span>
          <span className="bar-area"><span className="bar" style={{ width: `${(88 * n) / max}%` }} /><span className="bar-value">{n}</span></span>
          {active === label && <span className="chart-tip"><strong>{share}</strong><span>{label}</span></span>}
        </div>;
      })}
      <Table head={head} rows={named} />
    </section>
  );
}

export default function Dashboard() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [period, setPeriod] = useState("by_month");
  useEffect(() => { api.consultantStats().then(setData).catch((e) => setError(e.message)); }, []);
  if (!data) return <section className="panel">{error ? <p className="error" role="alert">{error}</p> : <p role="status">Chargement…</p>}</section>;
  const [, range, short, long] = PERIODS[period];
  return (
    <section className="panel dashboard">
      <h2>Tableau de bord</h2>
      {data.fictitious > 0 && <p className="notice">Dont <strong>{data.fictitious} demandes fictives</strong>, créées pour la démonstration.</p>}
      <dl className="tiles">
        {[["Demandes au total", data.total], ["Aujourd’hui", data.today], ["Ce mois-ci", data.this_month], ["À examiner", data.waiting]].map(([label, n]) => (
          <div key={label}><dt>{label}</dt><dd>{n}</dd></div>
        ))}
      </dl>
      {data.total === 0 ? <p className="empty">Aucune demande reçue pour l’instant.</p> : <>
        <section className="chart">
          <div className="chart-head">
            <h3>Demandes reçues, {range}</h3>
            <div className="period" role="group" aria-label="Période">
              {Object.entries(PERIODS).map(([key, [label]]) => <button key={key} aria-pressed={period === key} onClick={() => setPeriod(key)}>{label}</button>)}
            </div>
          </div>
          <Columns key={period} rows={data[period]} short={short} long={long} />
          <Table head="Période" rows={data[period].map((r) => [long(r.key), r.count])} />
        </section>
        <div className="chart-grid">
          <Bars title="Pays les plus demandés" head="Pays" rows={data.destinations} labels={COUNTRIES} total={data.total} />
          <Bars title="Motifs" head="Motif" rows={data.motives} labels={MOTIVES} total={data.total} />
          <Bars title="Où en sont les demandes" head="État" rows={data.statuses} labels={STATUS} total={data.total} />
        </div>
      </>}
    </section>
  );
}
