/**
 * Overview dashboard KPIs, system health indicator, and recent decisions table.
 */

import { fetchDecisions, fetchHealth, fetchMetrics } from "./api.js";
import {
    escapeHtml,
    formatConfidence,
    renderPriorityBadge,
    renderStatusBadge,
} from "./utils.js";

export async function refreshHealth() {
    const pill = document.getElementById("health-pill");
    const meta = document.getElementById("health-meta");
    try {
        const health = await fetchHealth();
        if (health.status === "ok" && health.database?.connected) {
            pill.textContent = "Healthy";
            pill.className = "badge badge-ok";
            meta.textContent = `SQLite connected • ${health.problem_statement}`;
        } else {
            pill.textContent = "Degraded";
            pill.className = "badge badge-error";
            meta.textContent = "SQLite connection degraded";
        }
    } catch (error) {
        pill.textContent = "Offline";
        pill.className = "badge badge-error";
        meta.textContent = error.message;
    }
}

export async function refreshDashboard({ onInspectDecision } = {}) {
    const errorEl = document.getElementById("overview-error");
    errorEl.classList.add("hidden");

    try {
        const [metricsData, recentData] = await Promise.all([
            fetchMetrics(),
            fetchDecisions({ limit: 8, offset: 0 }),
        ]);

        const stats = metricsData.decision_statistics || {};
        const priorities = stats.predicted_priority_breakdown || {};
        const statuses = stats.status_breakdown || {};
        const model = metricsData.model_metrics || null;

        document.getElementById("kpi-analyzed").textContent = String(
            stats.analyzed_decisions ?? 0
        );
        document.getElementById("kpi-total-sub").textContent = `${stats.total_decisions ?? 0} total DB records (${statuses.PENDING ?? 0} pending)`;
        document.getElementById("kpi-critical").textContent = String(priorities.Critical ?? 0);
        document.getElementById("kpi-high").textContent = String(priorities.High ?? 0);
        document.getElementById("kpi-medium").textContent = String(priorities.Medium ?? 0);
        document.getElementById("kpi-low").textContent = String(priorities.Low ?? 0);
        document.getElementById("kpi-needs-review").textContent = String(statuses.NEEDS_REVIEW ?? 0);
        document.getElementById("kpi-decided").textContent = String(statuses.DECIDED ?? 0);
        document.getElementById("kpi-avg-confidence").textContent = formatConfidence(
            stats.average_confidence
        );

        document.getElementById("summary-conflicts").textContent = String(
            stats.total_conflicts_detected ?? 0
        );
        document.getElementById("summary-missing").textContent = String(
            stats.total_missing_fields_flagged ?? 0
        );
        document.getElementById("summary-outcomes").textContent = String(
            stats.evaluated_outcomes ?? 0
        );
        document.getElementById("summary-live-acc").textContent =
            stats.live_outcome_accuracy !== null && stats.live_outcome_accuracy !== undefined
                ? `${(stats.live_outcome_accuracy * 100).toFixed(1)}%`
                : "No outcomes evaluated";

        const topbarModelBadge = document.getElementById("topbar-model-badge");
        if (model) {
            document.getElementById("summary-model-name").textContent = model.best_model_name;
            document.getElementById("summary-model-f1").textContent =
                model.best_model_metrics?.f1_weighted !== undefined
                    ? `${(model.best_model_metrics.f1_weighted * 100).toFixed(1)}%`
                    : "N/A";
            topbarModelBadge.textContent = `Model: ${model.best_model_name}`;
        } else {
            document.getElementById("summary-model-name").textContent = "Not trained";
            document.getElementById("summary-model-f1").textContent = "N/A";
            topbarModelBadge.textContent = "Model: Not trained";
        }

        const tbody = document.getElementById("overview-recent-body");
        const rows = recentData.decisions || [];
        if (!rows.length) {
            tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">No decisions found yet.</td></tr>';
            return;
        }

        tbody.innerHTML = rows
            .map(
                (row) => `
                <tr>
                    <td>#${escapeHtml(row.decision_id)}</td>
                    <td><code>${escapeHtml(row.ticket_id)}</code></td>
                    <td>${renderPriorityBadge(row.predicted_priority)}</td>
                    <td>${formatConfidence(row.confidence_score)}</td>
                    <td>${renderStatusBadge(row.decision_status)}</td>
                    <td>
                        <button class="btn btn-ghost btn-sm js-overview-inspect" data-decision-id="${escapeHtml(row.decision_id)}" type="button">
                            View
                        </button>
                    </td>
                </tr>`
            )
            .join("");

        tbody.querySelectorAll(".js-overview-inspect").forEach((btn) => {
            btn.addEventListener("click", () => {
                const id = Number(btn.dataset.decisionId);
                if (onInspectDecision) onInspectDecision(id);
            });
        });

        return metricsData;
    } catch (error) {
        errorEl.textContent = `Failed to load dashboard overview: ${error.message}`;
        errorEl.classList.remove("hidden");
        return null;
    }
}
