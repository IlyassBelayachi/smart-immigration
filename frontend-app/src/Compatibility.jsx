import React from "react";
import "./dashboard.css";

// Part des critères remplis, calculée par le serveur. Ce n'est pas une chance d'acceptation.
export default function Compatibility({ score }) {
  if (!score) return <p className="compat muted">Compatibilité : non évaluée, aucune règle en code pour ce parcours.</p>;
  const { met, failed, unknown, total, percent, confirmed } = score;
  if (met + failed === 0) return <p className="compat muted">Compatibilité : à évaluer, les {total} critères attendent des informations.</p>;
  return (
    <div className="compat">
      <p>
        <strong>Compatibilité {percent} %</strong> · {met} critère{met > 1 ? "s remplis" : " rempli"} sur {total}
        {failed > 0 && <span className="compat-fail"> · {failed} non rempli{failed > 1 ? "s" : ""}</span>}
        {unknown > 0 && <> · {unknown} information{unknown > 1 ? "s" : ""} manquante{unknown > 1 ? "s" : ""}</>}
      </p>
      <span className="compat-track" aria-hidden="true"><span style={{ width: `${percent}%` }} /></span>
      <small>{confirmed ? "D’après les données confirmées par un consultant." : "D’après les réponses du candidat, pas encore vérifiées."} Ce n’est pas une chance d’acceptation.</small>
    </div>
  );
}
