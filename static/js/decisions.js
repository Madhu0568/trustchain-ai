/**
 * Decision history table, Audit Inspector panel, and Outcome recording module.
 */

import { fetchDecisionDetail, fetchDecisions, submitOutcome } from "./api.js";
import {
    escapeHtml,
    formatConfidence,
    renderAuditSummaryHtml,
    renderPriorityBadge,
    renderStatusBadge,
} from "./utils.js";

const PAGE_SIZE = 12;

export function initDecisionsModule({ onOpenGraph, onOutcomeRecorded } = {}) {
    const state = {
        offset: 0,
        total: 0,
        status: "",
        priority: "",
        q: "",
        selectedDecisionId: null,
        sessionCache: new Map(), // Stores model_details/confidence_breakdown for tickets analyzed in this browser session
    };

    const searchInput = document.getElementById("filter-search");
    const statusSelect = document.getElementById("filter-status");
    const prioritySelect = document.getElementById("filter-priority");
    const applyBtn = document.getElementById("filter-apply-btn");
    const resetBtn = document.getElementById("filter-reset-btn");
    const prevBtn = document.getElementById("decisions-prev-btn");
    const nextBtn = document.getElementById("decisions-next-btn");
    const pageInfoEl = document.getElementById("decisions-page-info");
    const tableBody = document.getElementById("decisions-table-body");
    const tableErrorEl = document.getElementById("decisions-error");

    const detailLoading = document.getElementById("detail-loading");
    const detailError = document.getElementById("detail-error");
    const detailEmpty = document.getElementById("detail-empty");
    const detailContent = document.getElementById("detail-content");
    const openGraphBtn = document.getElementById("detail-open-graph-btn");

    function cacheAnalysisResult(result) {
        if (result && result.decision_id) {
            state.sessionCache.set(Number(result.decision_id), result);
        }
    }

    async function loadDecisionsList() {
        tableErrorEl.classList.add("hidden");
        try {
            const data = await fetchDecisions({
                limit: PAGE_SIZE,
                offset: state.offset,
                status: state.status,
                priority: state.priority,
                q: state.q,
            });

            state.total = data.total ?? 0;
            const rows = data.decisions || [];

            if (!rows.length) {
                tableBody.innerHTML =
                    '<tr><td colspan="8" class="empty-cell">No matching decisions found.</td></tr>';
            } else {
                tableBody.innerHTML = rows
                    .map(
                        (row) => `
                        <tr>
                            <td>#${escapeHtml(row.decision_id)}</td>
                            <td><code>${escapeHtml(row.ticket_id)}</code></td>
                            <td>${escapeHtml(row.category || "")}</td>
                            <td>${renderPriorityBadge(row.predicted_priority)}</td>
                            <td>${formatConfidence(row.confidence_score)}</td>
                            <td>${renderStatusBadge(row.decision_status)}</td>
                            <td class="muted">${escapeHtml(row.created_at || "")}</td>
                            <td>
                                <button class="btn btn-secondary btn-sm js-view-detail" data-decision-id="${escapeHtml(row.decision_id)}" type="button">
                                    View Details
                                </button>
                            </td>
                        </tr>`
                    )
                    .join("");

                tableBody.querySelectorAll(".js-view-detail").forEach((btn) => {
                    btn.addEventListener("click", () => {
                        inspectDecision(Number(btn.dataset.decisionId));
                    });
                });
            }

            const start = state.total === 0 ? 0 : state.offset + 1;
            const end = Math.min(state.offset + rows.length, state.total);
            pageInfoEl.textContent = `Showing ${start}-${end} of ${state.total}`;
            prevBtn.disabled = state.offset <= 0;
            nextBtn.disabled = state.offset + PAGE_SIZE >= state.total;
        } catch (error) {
            tableErrorEl.textContent = `Failed to load decisions: ${error.message}`;
            tableErrorEl.classList.remove("hidden");
        }
    }

    function renderOutcomeSection(record) {
        const outcome = record.outcome;
        const existingHtml = outcome
            ? `<div class="alert alert-ok" style="margin-top:0.65rem;">
                   <strong>Recorded Outcome:</strong> ${escapeHtml(outcome.actual_outcome)} &bull;
                   <strong>Prediction Correct:</strong> ${
                       outcome.prediction_correct === null || outcome.prediction_correct === undefined
                           ? "Pending (unpredicted or no ground-truth priority)"
                           : outcome.prediction_correct
                             ? "Yes (Correct)"
                             : "No (Incorrect)"
                   } &bull;
                   <span class="muted">Recorded at ${escapeHtml(outcome.recorded_at)}</span>
               </div>`
            : '<p class="muted" style="margin-top:0.35rem;">No post-decision outcome has been recorded yet.</p>';

        return `
            <div class="outcome-box">
                <h4>Post-Decision Outcome Recording</h4>
                <p class="muted">Records actual resolution outcome without modifying the original decision record.</p>
                ${existingHtml}
                <form id="outcome-form" class="outcome-form-grid">
                    <div class="form-field">
                        <label for="outcome-actual-text">Actual Outcome <span class="req">*</span></label>
                        <input id="outcome-actual-text" type="text" required placeholder="e.g. Confirmed Incident - Hotfix Deployed">
                    </div>
                    <div class="form-field">
                        <label for="outcome-actual-priority">Actual Priority <span class="muted">(optional)</span></label>
                        <select id="outcome-actual-priority">
                            <option value="">Use stored label / unspecified</option>
                            <option value="Critical">Critical</option>
                            <option value="High">High</option>
                            <option value="Medium">Medium</option>
                            <option value="Low">Low</option>
                        </select>
                    </div>
                    <button id="outcome-submit-btn" class="btn btn-primary btn-sm" type="submit">
                        Record Outcome
                    </button>
                </form>
                <div id="outcome-feedback" class="hidden mt-sm"></div>
            </div>
        `;
    }

    async function inspectDecision(decisionId, preloadedRecord = null) {
        state.selectedDecisionId = decisionId;
        if (preloadedRecord) {
            cacheAnalysisResult(preloadedRecord);
        }

        detailEmpty.classList.add("hidden");
        detailError.classList.add("hidden");
        detailContent.classList.add("hidden");
        detailLoading.classList.remove("hidden");
        openGraphBtn.classList.add("hidden");

        try {
            const record = await fetchDecisionDetail(decisionId);
            const cached = state.sessionCache.get(Number(decisionId));
            if (cached && !record.model_details) {
                record.model_details = cached.model_details;
                record.confidence_breakdown = cached.confidence_breakdown;
                record.missing_information_details = cached.missing_information_details;
            }

            detailContent.innerHTML =
                renderAuditSummaryHtml(record, { showQuickActions: false }) +
                renderOutcomeSection(record);
            detailContent.classList.remove("hidden");
            openGraphBtn.classList.remove("hidden");

            const outcomeForm = document.getElementById("outcome-form");
            const outcomeFeedback = document.getElementById("outcome-feedback");
            const outcomeBtn = document.getElementById("outcome-submit-btn");

            outcomeForm.addEventListener("submit", async (event) => {
                event.preventDefault();
                outcomeFeedback.className = "hidden mt-sm";

                const actualOutcome = document.getElementById("outcome-actual-text").value.trim();
                const actualPriority = document.getElementById("outcome-actual-priority").value;
                if (!actualOutcome) {
                    outcomeFeedback.textContent = "Please enter the actual outcome description.";
                    outcomeFeedback.className = "alert alert-error mt-sm";
                    return;
                }

                const payload = {
                    decision_id: decisionId,
                    actual_outcome: actualOutcome,
                };
                if (actualPriority) {
                    payload.actual_priority = actualPriority;
                }

                outcomeBtn.disabled = true;
                try {
                    const saved = await submitOutcome(payload);
                    const correctnessLabel =
                        saved.prediction_correct === null || saved.prediction_correct === undefined
                            ? "Unverified (no priority comparison available)"
                            : saved.prediction_correct
                              ? "Correct prediction"
                              : "Incorrect prediction";

                    outcomeFeedback.innerHTML = `Outcome saved for Decision #${escapeHtml(saved.decision_id)}: <strong>${escapeHtml(correctnessLabel)}</strong>.`;
                    outcomeFeedback.className = "alert alert-ok mt-sm";

                    await loadDecisionsList();
                    await inspectDecision(decisionId);
                    if (onOutcomeRecorded) onOutcomeRecorded(saved);
                } catch (err) {
                    outcomeFeedback.textContent = `Failed to record outcome: ${err.message}`;
                    outcomeFeedback.className = "alert alert-error mt-sm";
                } finally {
                    outcomeBtn.disabled = false;
                }
            });
        } catch (error) {
            detailError.textContent = `Failed to load decision #${decisionId}: ${error.message}`;
            detailError.classList.remove("hidden");
        } finally {
            detailLoading.classList.add("hidden");
        }
    }

    openGraphBtn.addEventListener("click", () => {
        if (state.selectedDecisionId && onOpenGraph) {
            onOpenGraph(state.selectedDecisionId);
        }
    });

    applyBtn.addEventListener("click", () => {
        state.status = statusSelect.value;
        state.priority = prioritySelect.value;
        state.q = searchInput.value.trim();
        state.offset = 0;
        loadDecisionsList();
    });

    searchInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            applyBtn.click();
        }
    });

    function resetFilters() {
        searchInput.value = "";
        statusSelect.value = "";
        prioritySelect.value = "";
        state.status = "";
        state.priority = "";
        state.q = "";
        state.offset = 0;
    }

    resetBtn.addEventListener("click", () => {
        resetFilters();
        loadDecisionsList();
    });

    prevBtn.addEventListener("click", () => {
        state.offset = Math.max(0, state.offset - PAGE_SIZE);
        loadDecisionsList();
    });

    nextBtn.addEventListener("click", () => {
        if (state.offset + PAGE_SIZE < state.total) {
            state.offset += PAGE_SIZE;
            loadDecisionsList();
        }
    });

    return {
        loadDecisionsList,
        inspectDecision,
        cacheAnalysisResult,
        resetFilters,
    };
}
