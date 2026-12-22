export const MOTIVES = {
  study: "Études",
  work: "Travail temporaire",
  skilled_work: "Travail qualifié (résidence)",
  family: "Regroupement familial",
  entrepreneur: "Entrepreneur / investisseur",
  visit: "Visite",
  protection: "Protection / asile",
  other: "Autre",
};
export const STATUS = {
  awaiting_review: "En attente d'examen",
  needs_info: "Complément demandé",
  approved: "Approuvée",
  rejected: "Refusée",
};
export const VERDICT = { MEETS: "Critère rempli", DOES_NOT_MEET: "Critère non rempli", UNKNOWN: "Information manquante" };
import { COUNTRIES } from "./countries.js";
export { COUNTRIES };
// Le corpus couvre aussi une zone qui n'est pas un pays.
export const ZONES = { ...COUNTRIES, US: "États-Unis", SCHENGEN: "Espace Schengen" };
