// Petit client pour l'API. Le cookie de session part automatiquement (même origine).
async function call(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options });
  if (res.status === 204) return null;
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* pas de JSON */
  }
  if (!res.ok) {
    const err = new Error(messageFrom(res.status, data));
    err.reasons = (data && data.reasons) || [];
    throw err;
  }
  return data;
}

function messageFrom(status, data) {
  const d = data && data.detail;
  if (status === 404 && d === "Not Found") return "La route demandée est indisponible. Vérifiez que le serveur correspond à cette version de l’application.";
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) {
    // Erreurs de validation : on affiche le premier message lisible.
    const first = d[0];
    const msg = (first.msg || "").replace(/^Value error, /, "");
    return msg || "Données invalides.";
  }
  return `Erreur ${status}`;
}

const json = (body) => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function readerFile(file) {
  const type = { pdf: "application/pdf", txt: "text/plain", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png" }[file.name.split(".").pop().toLowerCase()];
  return new File([file], file.name, { type: type || file.type });
}

export const api = {
  knowledgeHealth: () => call("/health"),
  askControlled: (question, country, pathway) => call("/ask/controlled", {
    method: "POST", ...json({ question, country, pathway: pathway || null })
  }),
  chat: (message, country, pathway, history) => call("/chat", {
    method: "POST", ...json({ message, country: country || null, pathway: pathway || null, history })
  }),
  askConsultant: (question, country, pathway) => call("/orchestrate", {
    method: "POST", ...json({ question, country, pathway: pathway || null })
  }),
  orchestrations: () => call("/orchestrate"),
  reviewRequest: (requestId) => call(`/orchestrate/requests/${requestId}`, { method: "POST" }),
  resumeOrchestration: (id, approved, note, fields = [], criteria = undefined) => call(`/orchestrate/${id}/resume`, {
    method: "POST", ...json({ approved, note, fields, criteria })
  }),
  me: () => call("/auth/me"),
  register: (body) => call("/auth/register", { method: "POST", ...json(body) }),
  login: (body) => call("/auth/login", { method: "POST", ...json(body) }),
  logout: () => call("/auth/logout", { method: "POST" }),
  updateProfile: (body) => call("/auth/me", { method: "PATCH", ...json(body) }),
  profile: () => call("/profile"),
  saveProfile: (values) => call("/profile", { method: "PUT", ...json({ values }) }),
  addProfileDocument: (kind, file) => {
    const form = new FormData();
    form.set("kind", kind);
    form.set("file", file);
    return call("/profile/documents", { method: "POST", body: form });
  },
  readPassport: (documentId) => call(`/profile/documents/${documentId}/passport`, { method: "POST" }),
  savePassport: (number, expiry) => call("/profile/passport", { method: "PUT", ...json({ number, expiry }) }),
  deleteProfileDocument: (id) => call(`/profile/documents/${id}`, { method: "DELETE" }),
  profileDocumentUrl: (id) => `/profile/documents/${id}`,
  profileDocumentFile: async (item) => {
    const res = await fetch(`/profile/documents/${item.id}`, { credentials: "same-origin" });
    if (!res.ok) throw new Error("Ce document n’est plus disponible dans votre profil.");
    return new File([await res.blob()], item.filename, { type: item.media_type });
  },
  challenge: () => call("/auth/signup/challenge"),
  signup: (form) => call("/auth/signup", { method: "POST", body: form }),
  verifyEmail: (token) => call("/auth/verify-email", { method: "POST", ...json({ token }) }),
  resendConfirmation: (email) => call("/auth/resend-confirmation", { method: "POST", ...json({ email }) }),
  forgotPassword: (email) => call("/auth/forgot-password", { method: "POST", ...json({ email }) }),
  resetPassword: (token, password) => call("/auth/reset-password", { method: "POST", ...json({ token, password }) }),
  myRequests: () => call("/requests"),
  formOptions: () => call("/requests/form-options"),
  orientation: (answers) => call("/requests/orientation", { method: "POST", ...json(answers) }),
  interview: (answers, confirmed = false) => call("/requests/orientation/interview", { method: "POST", ...json({ answers, confirmed }) }),
  readSpecimen: (kind, file) => call(`/dossier/documents/${kind}`, {
    method: "POST", body: readerFile(file)
  }),
  supplement: (id, message) => call(`/requests/${id}/supplement`, { method: "POST", ...json({ message }) }),
  createRequest: (body, pieces) => {
    if (!pieces?.length) return call("/requests", { method: "POST", ...json(body) });
    const form = new FormData();
    form.set("payload", JSON.stringify({ ...body, profile: { ...body.profile, extracted_documents: pieces.map(p => p.result) } }));
    pieces.forEach(p => form.append("files", readerFile(p.file)));
    return call("/requests/with-documents", { method: "POST", body: form });
  },
  requestDocumentUrl: (requestId, id) => `/consultant/requests/${requestId}/documents/${id}`,
  originalPdfUrl: (id) => `/consultant/requests/${id}/original-pdf`,
  consultantRequests: () => call("/consultant/requests"),
  consultantStats: () => call("/consultant/stats"),
  appointmentSlots: (week) => call("/appointments/slots" + (week ? `?week=${week}` : "")),
  myAppointments: () => call("/appointments/mine"),
  bookAppointment: (starts_at, topic) => call("/appointments", { method: "POST", ...json({ starts_at, topic }) }),
  payAppointment: (id, card) => call(`/appointments/${id}/pay`, { method: "POST", ...json({ card }) }),
  cancelAppointment: (id) => call(`/appointments/${id}/cancel`, { method: "POST" }),
  consultantAppointments: () => call("/consultant/appointments"),
  cancelAsConsultant: (id, reason) => call(`/consultant/appointments/${id}/cancel`, { method: "POST", ...json({ reason }) }),
  decide: (id, body) => call(`/consultant/requests/${id}/decision`, { method: "POST", ...json(body) }),
};
