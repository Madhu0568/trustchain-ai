/**
 * Shared UI formatting and HTML-escaping utilities.
 */

export function escapeHtml(value) {
    if (value === null || value === undefined) {
        return "";
    }
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

export function formatConfidence(score) {
    if (score === null || score === undefined || Number.isNaN(Number(score))) {
        return "N/A";
    }
    return `${(Number(score) * 100).toFixed(1)}%`;
}

export function formatProbability(score) {
    if (score === null || score === undefined || Number.isNaN(Number(score))) {
        return "Unavailable";
    }
    return `${(Number(score) * 100).toFixed(1)}%`;
}

export function renderPriorityBadge(priority) {
    if (!priority) {
        return '<span class="badge badge-muted">Unpredicted</span>';
    }
    const safe = escapeHtml(priority);
    return `<span class="badge prio-${safe}">${safe}</span>`;
}

export function renderStatusBadge(status) {
    const safe = escapeHtml(status || "UNKNOWN");
    if (status === "DECIDED") {
        return `<span class="badge badge-ok">${safe}</span>`;
    }
    if (status === "NEEDS_REVIEW") {
        return `<span class="badge badge-warn">${safe}</span>`;
    }
    if (status === "PENDING") {
        return `<span class="badge badge-muted">${safe}</span>`;
    }
    return `<span class="badge badge-info">${safe}</span>`;
}

export function renderAuditSummaryHtml(record, handlers = {}) {
    const ticket = record.ticket || {};
    const modelDetails = record.model_details || null;
    const confBreakdown = record.confidence_breakdown || null;
    const rawProbText = modelDetails
        ? formatProbability(modelDetails.raw_probability)
        : "Unavailable (historical record)";
    const calProbText = modelDetails
        ? modelDetails.used_calibrated
            ? formatProbability(modelDetails.calibrated_probability)
            : "Not calibrated"
        : "Unavailable (historical record)";

    const evidenceItems = record.evidence_items || [];
    const conflicts = record.conflicts || [];
    const missingItems = record.missing_information_details || record.missing_information || [];
    const steps = record.reasoning_steps || [];

    const evidenceHtml = evidenceItems.length
        ? `<ul class="audit-list">${evidenceItems
              .map(
                  (ev) => `
                  <li class="audit-list-item">
                      <div style="display:flex;justify-content:space-between;gap:0.5rem;margin-bottom:0.25rem;">
                          <span class="badge badge-info">${escapeHtml(ev.evidence_type)}</span>
                          <span class="muted">${escapeHtml(ev.source_name)} (Rel: ${Number(ev.reliability_score).toFixed(2)})</span>
                      </div>
                      <div>${escapeHtml(ev.evidence_text)}</div>
                  </li>`
              )
              .join("")}</ul>`
        : '<p class="muted">No evidence items recorded.</p>';

    const conflictsHtml = conflicts.length
        ? `<ul class="audit-list">${conflicts
              .map(
                  (c) => `
                  <li class="audit-list-item conflict-item">
                      <strong>Conflict #${escapeHtml(c.conflict_id)}</strong>
                      <div>${escapeHtml(c.conflict_description)}</div>
                      <span class="muted">Evidence #${escapeHtml(c.evidence_id_1)} vs Evidence #${escapeHtml(c.evidence_id_2)}</span>
                  </li>`
              )
              .join("")}</ul>`
        : '<p class="muted">No conflicting evidence detected.</p>';

    const missingHtml = missingItems.length
        ? `<ul class="audit-list">${missingItems
              .map(
                  (m) => `
                  <li class="audit-list-item missing-item">
                      <div style="display:flex;justify-content:space-between;gap:0.5rem;">
                          <strong>${escapeHtml(m.missing_field)}</strong>
                          <span class="badge badge-warn">${escapeHtml(m.importance)}</span>
                      </div>
                      ${m.reason ? `<div class="muted" style="margin-top:0.2rem;">${escapeHtml(m.reason)}</div>` : ""}
                  </li>`
              )
              .join("")}</ul>`
        : '<p class="muted">No missing or invalid fields flagged.</p>';

    const stepsHtml = steps.length
        ? `<ol class="timeline">${steps
              .map(
                  (s) => `
                  <li class="timeline-step">
                      <span class="step-num">${escapeHtml(s.step_order)}</span>
                      <span>${escapeHtml(s.step_description)}</span>
                  </li>`
              )
              .join("")}</ol>`
        : '<p class="muted">No reasoning steps recorded yet.</p>';

    const reductionHtml =
        confBreakdown && confBreakdown.reduction_factors && confBreakdown.reduction_factors.length
            ? `<div class="alert alert-warn" style="margin-top:0.75rem;">
                   <strong>Confidence Adjustments:</strong> ${escapeHtml(confBreakdown.reduction_factors.join(" "))}
               </div>`
            : "";

    const actionButtonsHtml = handlers.showQuickActions
        ? `<div class="form-actions mt-md">
               <button class="btn btn-secondary btn-sm js-open-inspector" data-decision-id="${escapeHtml(record.decision_id)}" type="button">
                   Open in Audit Inspector
               </button>
               <button class="btn btn-ghost btn-sm js-open-graph" data-decision-id="${escapeHtml(record.decision_id)}" type="button">
                   View Evidence Graph
               </button>
           </div>`
        : "";

    return `
        <div class="audit-summary-strip">
            <div class="audit-metric-box">
                <span class="label">Decision / Ticket</span>
                <span class="val">#${escapeHtml(record.decision_id)} &bull; ${escapeHtml(record.ticket_id)}</span>
            </div>
            <div class="audit-metric-box">
                <span class="label">Predicted Priority</span>
                <span class="val">${renderPriorityBadge(record.predicted_priority)}</span>
            </div>
            <div class="audit-metric-box">
                <span class="label">Decision Status</span>
                <span class="val">${renderStatusBadge(record.decision_status)}</span>
            </div>
            <div class="audit-metric-box">
                <span class="label">Final Adjusted Confidence</span>
                <span class="val text-cyan">${formatConfidence(record.confidence_score)}</span>
            </div>
            <div class="audit-metric-box">
                <span class="label">Raw Model Probability</span>
                <span class="val">${escapeHtml(rawProbText)}</span>
            </div>
            <div class="audit-metric-box">
                <span class="label">Calibrated Probability</span>
                <span class="val">${escapeHtml(calProbText)}</span>
            </div>
        </div>

        <div class="sub-card">
            <h4>Ticket Context (${escapeHtml(record.created_at || "N/A")})</h4>
            <p><strong>Category:</strong> ${escapeHtml(ticket.category || "N/A")} &bull;
               <strong>Reported Severity:</strong> ${escapeHtml(ticket.reported_severity ?? "Missing")} &bull;
               <strong>Affected Users:</strong> ${escapeHtml(ticket.affected_users ?? "Missing")} &bull;
               <strong>System Status:</strong> ${escapeHtml(ticket.system_status ?? "Missing")} &bull;
               <strong>Failure Rate:</strong> ${ticket.transaction_failure_rate !== null && ticket.transaction_failure_rate !== undefined ? escapeHtml(`${ticket.transaction_failure_rate}%`) : "Missing"}</p>
            <p class="muted" style="margin-top:0.35rem;">${escapeHtml(ticket.customer_message || "No customer message provided.")}</p>
        </div>

        ${reductionHtml}

        <div class="audit-columns">
            <div class="sub-card">
                <h4>Evidence &amp; Source Provenance (${evidenceItems.length})</h4>
                ${evidenceHtml}
            </div>
            <div class="sub-card">
                <h4>Conflicting Evidence (${conflicts.length})</h4>
                ${conflictsHtml}
                <h4 style="margin-top:1rem;">Missing Information (${missingItems.length})</h4>
                ${missingHtml}
            </div>
        </div>

        <div class="sub-card mt-md">
            <h4>Explainable Reasoning Timeline</h4>
            ${stepsHtml}
        </div>

        ${actionButtonsHtml}
    `;
}
