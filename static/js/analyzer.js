/**
 * Ticket Analyzer & Batch Auditing UI module.
 */

import { analyzeTicket, runBatchAudit } from "./api.js";
import { escapeHtml, renderAuditSummaryHtml, renderPriorityBadge, renderStatusBadge } from "./utils.js";

const PRESETS = {
    normal: {
        ticket_id: "",
        category: "Minor Complaint",
        customer_message:
            "CSV column header capitalization looks slightly inconsistent in exported monthly reports.",
        reported_severity: "Low",
        affected_users: "2",
        system_status: "Operational",
        transaction_failure_rate: "0.1",
        source: "Enterprise Support Email",
    },
    conflicting: {
        ticket_id: "",
        category: "Payment Failure",
        customer_message:
            "Payment server is down and multiple customers cannot complete checkout transactions.",
        reported_severity: "Critical",
        affected_users: "180",
        system_status: "Operational",
        transaction_failure_rate: "0.0",
        source: "Customer Portal",
    },
    missing: {
        ticket_id: "",
        category: "Server Outage",
        customer_message:
            "Customer dashboard appears unreachable for our regional office.",
        reported_severity: "",
        affected_users: "",
        system_status: "",
        transaction_failure_rate: "",
        source: "Live Chat",
    },
};

const SAMPLE_BATCH = {
    tickets: [
        {
            category: "Login Problem",
            customer_message:
                "SSO authentication is rejecting all enterprise workspace logins with invalid token errors.",
            reported_severity: "Critical",
            affected_users: 350,
            system_status: "Outage",
            transaction_failure_rate: 48.5,
            source: "Automated Monitoring Alert",
        },
        {
            category: "Payment Failure",
            customer_message:
                "Payment server appears down and multiple customers cannot complete transactions.",
            reported_severity: "High",
            affected_users: 90,
            system_status: "Operational",
            transaction_failure_rate: 0.0,
            source: "Customer Portal",
        },
    ],
};

export function initAnalyzer({ onAnalyzed, onOpenInspector, onOpenGraph } = {}) {
    const form = document.getElementById("analyze-form");
    const submitBtn = document.getElementById("analyze-submit-btn");
    const loadingEl = document.getElementById("analyze-loading");
    const errorEl = document.getElementById("analyze-error");
    const emptyEl = document.getElementById("analyze-empty");
    const resultEl = document.getElementById("analyze-result-content");

    const fields = {
        ticket_id: document.getElementById("input-ticket-id"),
        category: document.getElementById("input-category"),
        customer_message: document.getElementById("input-customer-message"),
        reported_severity: document.getElementById("input-reported-severity"),
        affected_users: document.getElementById("input-affected-users"),
        system_status: document.getElementById("input-system-status"),
        transaction_failure_rate: document.getElementById("input-failure-rate"),
        source: document.getElementById("input-source"),
    };

    function applyPreset(presetKey) {
        const preset = PRESETS[presetKey];
        if (!preset) return;
        Object.entries(preset).forEach(([key, val]) => {
            if (fields[key]) fields[key].value = val;
        });
        errorEl.classList.add("hidden");
    }

    document.querySelectorAll("[data-preset]").forEach((btn) => {
        btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
    });

    document.getElementById("preset-clear-btn").addEventListener("click", () => {
        form.reset();
        errorEl.classList.add("hidden");
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        errorEl.classList.add("hidden");

        const category = fields.category.value.trim();
        const message = fields.customer_message.value.trim();
        const hasTelemetry =
            fields.reported_severity.value ||
            fields.affected_users.value !== "" ||
            fields.system_status.value ||
            fields.transaction_failure_rate.value !== "";

        if (!category) {
            errorEl.textContent = "Please select a ticket category before analyzing.";
            errorEl.classList.remove("hidden");
            return;
        }
        if (!message && !hasTelemetry) {
            errorEl.textContent =
                "Provide either a customer message or at least one severity/telemetry value.";
            errorEl.classList.remove("hidden");
            return;
        }

        const payload = {
            category,
            source: fields.source.value || "Customer Portal",
        };
        if (fields.ticket_id.value.trim()) {
            payload.ticket_id = fields.ticket_id.value.trim();
        }
        if (message) {
            payload.customer_message = message;
        }
        if (fields.reported_severity.value) {
            payload.reported_severity = fields.reported_severity.value;
        }
        if (fields.affected_users.value !== "") {
            payload.affected_users = Number(fields.affected_users.value);
        }
        if (fields.system_status.value) {
            payload.system_status = fields.system_status.value;
        }
        if (fields.transaction_failure_rate.value !== "") {
            payload.transaction_failure_rate = Number(fields.transaction_failure_rate.value);
        }

        submitBtn.disabled = true;
        loadingEl.classList.remove("hidden");

        try {
            const responseData = await analyzeTicket(payload);
            emptyEl.classList.add("hidden");
            resultEl.innerHTML = renderAuditSummaryHtml(responseData, {
                showQuickActions: true,
            });
            resultEl.classList.remove("hidden");

            resultEl.querySelectorAll(".js-open-inspector").forEach((btn) => {
                btn.addEventListener("click", () => {
                    if (onOpenInspector) onOpenInspector(Number(btn.dataset.decisionId), responseData);
                });
            });
            resultEl.querySelectorAll(".js-open-graph").forEach((btn) => {
                btn.addEventListener("click", () => {
                    if (onOpenGraph) onOpenGraph(Number(btn.dataset.decisionId));
                });
            });

            if (onAnalyzed) onAnalyzed(responseData);
        } catch (error) {
            errorEl.textContent = `Analysis failed: ${error.message}`;
            errorEl.classList.remove("hidden");
        } finally {
            submitBtn.disabled = false;
            loadingEl.classList.add("hidden");
        }
    });

    // Batch Audit handling
    const batchForm = document.getElementById("batch-audit-form");
    const batchInput = document.getElementById("batch-json-input");
    const batchSubmit = document.getElementById("batch-submit-btn");
    const batchLoading = document.getElementById("batch-loading");
    const batchError = document.getElementById("batch-error");
    const batchResultContainer = document.getElementById("batch-result-container");

    document.getElementById("batch-sample-btn").addEventListener("click", () => {
        batchInput.value = JSON.stringify(SAMPLE_BATCH, null, 2);
        batchError.classList.add("hidden");
    });

    batchForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        batchError.classList.add("hidden");
        batchResultContainer.innerHTML = "";

        let parsed;
        try {
            parsed = JSON.parse(batchInput.value);
        } catch {
            batchError.textContent = "Batch input must be valid JSON.";
            batchError.classList.remove("hidden");
            return;
        }

        const ticketsList = Array.isArray(parsed) ? parsed : parsed?.tickets;
        if (!Array.isArray(ticketsList) || ticketsList.length === 0) {
            batchError.textContent = 'Provide a non-empty JSON array or {"tickets": [...]} object.';
            batchError.classList.remove("hidden");
            return;
        }

        batchSubmit.disabled = true;
        batchLoading.classList.remove("hidden");

        try {
            const summary = await runBatchAudit(ticketsList);
            const rowsHtml = (summary.results || [])
                .map(
                    (r) => `
                    <tr>
                        <td>#${escapeHtml(r.decision_id)}</td>
                        <td><code>${escapeHtml(r.ticket_id)}</code></td>
                        <td>${renderPriorityBadge(r.predicted_priority)}</td>
                        <td>${(Number(r.confidence_score) * 100).toFixed(1)}%</td>
                        <td>${renderStatusBadge(r.decision_status)}</td>
                        <td>${(r.conflicts || []).length}</td>
                        <td>
                            <button class="btn btn-secondary btn-sm js-batch-view-detail" data-decision-id="${escapeHtml(r.decision_id)}" type="button">
                                View Details
                            </button>
                        </td>
                    </tr>`
                )
                .join("");

            const errHtml = (summary.errors || []).length
                ? `<div class="alert alert-warn mt-sm">
                       <strong>Skipped / Failed Items:</strong>
                       ${summary.errors
                           .map((e) => `<div>Row ${escapeHtml(e.index)}: ${escapeHtml(e.message)}</div>`)
                           .join("")}
                   </div>`
                : "";

            batchResultContainer.innerHTML = `
                <div class="alert alert-ok">
                    Batch complete: <strong>${escapeHtml(summary.analyzed)}</strong> analyzed,
                    <strong>${escapeHtml(summary.skipped_duplicates)}</strong> duplicates skipped,
                    <strong>${escapeHtml(summary.failed)}</strong> failed (of ${escapeHtml(summary.total)} total).
                </div>
                ${errHtml}
                ${
                    rowsHtml
                        ? `<div class="table-wrap">
                               <table class="data-table">
                                   <thead>
                                       <tr>
                                           <th>Decision ID</th>
                                           <th>Ticket ID</th>
                                           <th>Priority</th>
                                           <th>Confidence</th>
                                           <th>Status</th>
                                           <th>Conflicts</th>
                                           <th>Action</th>
                                       </tr>
                                   </thead>
                                   <tbody>${rowsHtml}</tbody>
                               </table>
                           </div>`
                        : ""
                }
            `;

            const resultsById = new Map(
                (summary.results || []).map((item) => [Number(item.decision_id), item])
            );
            batchResultContainer.querySelectorAll(".js-batch-view-detail").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const id = Number(btn.dataset.decisionId);
                    if (onOpenInspector) onOpenInspector(id, resultsById.get(id) || null);
                });
            });

            if (onAnalyzed) onAnalyzed(summary);
        } catch (error) {
            batchError.textContent = `Batch audit failed: ${error.message}`;
            batchError.classList.remove("hidden");
        } finally {
            batchSubmit.disabled = false;
            batchLoading.classList.add("hidden");
        }
    });
}
