import React, { useState } from "react";
import { api } from "./api.js";
import { ApplicationField, DateField } from "./ApplicationField.jsx";

const GROUPS = [
  ["Situation personnelle", ["nationality", "residence", "situation", "accompanying", "previous_applications"]],
  ["Études et langues", ["education", "qualification", "languages", "certifications"]],
  ["Expérience professionnelle", ["occupation", "experience", "career"]],
  ["Financement", ["funding", "budget"]],
];
const READABLE_FILES = ".pdf,.jpg,.jpeg,.png";

// Le champ montant garde la devise même sans montant (« MAD ») : ce n'est pas une réponse.
const answered = value => Boolean(value) && !value.startsWith(" ");

const frenchDate = iso => iso.split("-").reverse().join("/");

/** Valeurs lues sur le passeport, ou champs vides si la lecture a échoué. Rien n'est enregistré avant la confirmation. */
function PassportConfirmation({ reading, onSaved, onCancel }) {
  const [form, setForm] = useState({ number: reading.number ?? "", expiry: reading.expiry ?? "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = key => event => setForm({ ...form, [key]: event.target.value });

  const save = async event => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try { await onSaved(await api.savePassport(form.number, form.expiry)); }
    catch (err) { setError(err.message); setBusy(false); }
  };

  return <form className="application-section passport-reading" onSubmit={save}>
    <h4>{reading.number ? "Voici ce que j’ai lu sur votre passeport" : "Informations du passeport"}</h4>
    {reading.problem
      ? <p className="error" role="alert">{reading.problem}</p>
      : reading.number && <p className="hint" role="status">Comparez avec le document, corrigez si besoin, puis confirmez. Rien n’est encore enregistré.</p>}
    {reading.expired && <p className="error">Ce passeport est expiré.</p>}
    {reading.name_matches === false && <p className="error">Le nom lu sur ce passeport n’est pas celui de votre compte. Vérifiez que c’est le bon document.</p>}
    <div className="grid2">
      <label className="application-field">Numéro de passeport<input value={form.number} onChange={set("number")} maxLength={20} autoComplete="off" required /></label>
      <DateField label="Date d’expiration du passeport" value={form.expiry} onChange={set("expiry")} required />
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="row"><button className="primary" disabled={busy}>Confirmer et enregistrer</button><button type="button" onClick={onCancel}>Annuler</button></div>
  </form>;
}

function Identity({ user, onUser, expiry }) {
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ full_name: user.full_name, passport: "" });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const save = async event => {
    event.preventDefault();
    setError("");
    try {
      const body = { full_name: form.full_name };
      if (form.passport) body.passport = form.passport;
      onUser(await api.updateProfile(body));
      setForm({ ...form, passport: "" });
      setEditing(false);
      setMessage("Identité mise à jour.");
    } catch (err) {
      setError(err.message);
    }
  };

  if (editing) return <form onSubmit={save}>
    <h3>Identité</h3>
    <div className="grid2">
      <label>Nom complet<input value={form.full_name} onChange={event => setForm({ ...form, full_name: event.target.value })} required /></label>
      <label>Numéro de passeport (facultatif)
        <input value={form.passport} placeholder={user.has_passport ? "Déjà enregistré" : "6 à 12 lettres ou chiffres"}
          onChange={event => setForm({ ...form, passport: event.target.value })} />
      </label>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="row"><button className="primary">Enregistrer</button><button type="button" onClick={() => setEditing(false)}>Annuler</button></div>
  </form>;

  return <section>
    <h3>Identité</h3>
    <dl className="facts-list">
      <div><dt>Nom</dt><dd>{user.full_name}</dd></div>
      <div><dt>Email</dt><dd>{user.email}</dd></div>
      <div><dt>CIN</dt><dd>{user.cin_masked}</dd></div>
      <div><dt>Passeport</dt><dd>{!user.has_passport ? "Pas encore ajouté" : expiry ? `Enregistré, expire le ${frenchDate(expiry)}` : "Enregistré"}</dd></div>
    </dl>
    <button type="button" onClick={() => { setMessage(""); setEditing(true); }}>Modifier mon identité</button>
    {message && <p className="muted" role="status">{message}</p>}
  </section>;
}

function Answers({ profile, onSaved }) {
  const [draft, setDraft] = useState(profile.values);
  const [base, setBase] = useState(profile.values);
  const [status, setStatus] = useState({});
  const [busy, setBusy] = useState(false);
  if (base !== profile.values) { // profil complété depuis une demande : on repart des valeurs enregistrées
    setBase(profile.values);
    setDraft(profile.values);
  }

  const save = async event => {
    event.preventDefault();
    setBusy(true);
    setStatus({});
    try {
      const { values } = await api.saveProfile(Object.fromEntries(Object.entries(draft).filter(([, value]) => answered(value))));
      onSaved(values);
      setStatus({ message: "Informations enregistrées. Vos prochaines demandes seront préremplies." });
    } catch (err) {
      setStatus({ error: err.message });
    } finally {
      setBusy(false);
    }
  };

  return <form onSubmit={save}>
    {GROUPS.map(([title, keys]) => (
      <fieldset key={title} className="application-section">
        <legend>{title}</legend>
        <div className="grid2">
          {keys.filter(key => profile.fields[key]).map(key => (
            <ApplicationField key={key} name={key} label={profile.fields[key]} value={draft[key] ?? ""}
              onChange={value => { setStatus({}); setDraft(current => ({ ...current, [key]: value })); }} />
          ))}
        </div>
      </fieldset>
    ))}
    {status.error && <p className="error" role="alert">{status.error}</p>}
    {status.message && <p className="ok" role="status">{status.message}</p>}
    <button className="primary" disabled={busy}>{busy ? "Enregistrement…" : "Enregistrer mes informations"}</button>
  </form>;
}

function Documents({ profile, onChange, onPassport }) {
  const [kind, setKind] = useState("passport");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [reading, setReading] = useState(null);

  // Une lecture ratée n'est pas une impasse : le candidat remplit les mêmes champs à la main.
  const readPassport = async item => {
    setReading(null);
    try { setReading({ ...await api.readPassport(item.id), id: item.id }); }
    catch (err) { setReading({ problem: err.message, id: item.id }); }
  };

  const run = async action => {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };

  return <section>
    <h3>Mes documents</h3>
    <p className="muted">PDF, JPG ou PNG, 5 Mo maximum. Pour la démonstration, n’envoyez que des documents fictifs « SPÉCIMEN ».</p>
    {profile.documents.length === 0 && <p className="candidate-empty">Aucun document pour l’instant.</p>}
    <ul className="document-list">
      {profile.documents.map(item => <li key={item.id}>
        <span><strong>{item.label}</strong> <a href={api.profileDocumentUrl(item.id)}>{item.filename}</a></span>
        {item.kind === "passport" && <button type="button" className="link" disabled={busy} onClick={() => run(() => readPassport(item))}>Lire ce passeport</button>}
        <button type="button" className="link" disabled={busy} aria-label={`Supprimer ${item.filename}`} onClick={() => run(async () => {
          await api.deleteProfileDocument(item.id);
          onChange(documents => documents.filter(other => other.id !== item.id));
          setReading(current => current?.id === item.id ? null : current);
        })}>Supprimer</button>
      </li>)}
    </ul>
    <div className="grid2">
      <label>Type de document
        <select value={kind} disabled={busy} onChange={event => setKind(event.target.value)}>
          {Object.entries(profile.document_kinds).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
        </select>
      </label>
      <label>Ajouter un fichier
        <input type="file" accept={READABLE_FILES} disabled={busy} onChange={event => {
          const file = event.target.files[0];
          event.target.value = "";
          if (file) run(async () => {
            const added = await api.addProfileDocument(kind, file);
            onChange(documents => [...documents, added]);
            if (added.kind === "passport") await readPassport(added);
          });
        }} />
      </label>
    </div>
    {kind === "passport" && <p className="hint">Le numéro et la date d’expiration seront lus automatiquement. <a href="/profile/passport/specimen">Télécharger un passeport fictif</a></p>}
    {busy && <p role="status">{kind === "passport" ? "Lecture du document…" : "Mise à jour…"}</p>}
    {reading && <PassportConfirmation key={reading.id} reading={reading} onCancel={() => setReading(null)}
      onSaved={async passport => { await onPassport(passport); setReading(null); }} />}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}

export default function Profile({ user, onUser, profile, onProfile }) {
  const keys = Object.keys(profile?.fields ?? {});
  const filled = keys.filter(key => profile.values[key]).length;
  return <div className="application-form profile-form">
    <h2>Mon profil</h2>
    <p>Remplissez ces informations une seule fois. Elles seront reprises dans chaque nouvelle demande, où vous pourrez encore les modifier.</p>
    {profile && <p className="profile-progress">
      <progress value={filled} max={keys.length} aria-label="Informations renseignées" />
      <span>{filled} informations sur {keys.length} · {profile.documents.length} document{profile.documents.length > 1 ? "s" : ""}</span>
    </p>}
    <Identity user={user} onUser={onUser} expiry={profile?.passport.expiry} />
    {profile && <>
      <Answers profile={profile} onSaved={values => onProfile(current => ({ ...current, values }))} />
      <Documents profile={profile} onChange={update => onProfile(current => ({ ...current, documents: update(current.documents) }))}
        onPassport={async passport => {
          onProfile(current => ({ ...current, passport }));
          onUser(await api.me());
        }} />
    </>}
  </div>;
}
