import React from "react";
import {findingKind, findingRisk, kindLabels, legacyRequest, riskLabels, stateLabels} from "./findings.mjs";

export default function FindingLabels({item, showStatus=false}) {
  const risk = findingRisk(item);
  const request = legacyRequest(item);
  return <span className="finding-labels">
    {request && <span>{request}</span>}
    <span className="finding-kind">{kindLabels[findingKind(item)]}</span>
    <span className={"finding-risk risk-"+risk}>{riskLabels[risk]}</span>
    {showStatus && <span className="finding-state">{stateLabels[item.status]}</span>}
  </span>;
}
