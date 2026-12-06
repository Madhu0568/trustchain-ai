/**
 * Chart.js Analytics Dashboard powered strictly by GET /api/metrics.
 */

import { fetchMetrics } from "./api.js";
import { formatConfidence } from "./utils.js";

const charts = {};

function destroyChart(key) {
    if (charts[key]) {
        charts[key].destroy();
        delete charts[key];
    }
}

export async function refreshAnalytics(cachedMetrics = null) {
    const errorEl = document.getElementById("analytics-error");
    const warningEl = document.getElementById("analytics-chart-warning");
    errorEl.classList.add("hidden");
    warningEl.classList.add("hidden");

    try {
        const data = cachedMetrics || (await fetchMetrics());
        const model = data.model_metrics;
        const stats = data.decision_statistics || {};

        document.getElementById("analytics-avg-conf").textContent = formatConfidence(
            stats.average_confidence
        );
        document.getElementById("analytics-eval-count").textContent = String(
            stats.evaluated_outcomes ?? 0
        );
        document.getElementById("analytics-live-acc").textContent =
            stats.live_outcome_accuracy !== null && stats.live_outcome_accuracy !== undefined
                ? `${(stats.live_outcome_accuracy * 100).toFixed(1)}%`
                : "N/A";

        if (typeof window.Chart === "undefined") {
            warningEl.textContent =
                "Chart.js could not be loaded (offline or blocked CDN). Numerical metrics are still displayed above.";
            warningEl.classList.remove("hidden");
            return;
        }

        const commonFontColor = "#94a3b8";
        const gridColor = "rgba(148, 163, 184, 0.12)";

        // A. Model Comparison
        destroyChart("model");
        if (model && model.candidates) {
            document.getElementById("analytics-model-subtitle").textContent =
                `Selected best model: ${model.best_model_name} (Test set: ${model.test_samples} samples)`;
            const names = Object.keys(model.candidates);
            const metricKey = (k) => names.map((n) => Number((model.candidates[n][k] * 100).toFixed(2)));

            charts.model = new window.Chart(document.getElementById("chart-model-comparison"), {
                type: "bar",
                data: {
                    labels: names,
                    datasets: [
                        { label: "Accuracy %", data: metricKey("accuracy"), backgroundColor: "#38bdf8" },
                        { label: "Precision %", data: metricKey("precision_weighted"), backgroundColor: "#3b82f6" },
                        { label: "Recall %", data: metricKey("recall_weighted"), backgroundColor: "#8b5cf6" },
                        { label: "F1-Score %", data: metricKey("f1_weighted"), backgroundColor: "#22c55e" },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { labels: { color: commonFontColor } } },
                    scales: {
                        x: { ticks: { color: commonFontColor }, grid: { color: gridColor } },
                        y: { min: 0, max: 100, ticks: { color: commonFontColor }, grid: { color: gridColor } },
                    },
                },
            });
        }

        // B. Decision Distribution (DECIDED vs NEEDS_REVIEW)
        destroyChart("decision");
        const statusBreakdown = stats.status_breakdown || {};
        const decidedCount = statusBreakdown.DECIDED ?? 0;
        const reviewCount = statusBreakdown.NEEDS_REVIEW ?? 0;
        const pendingCount = statusBreakdown.PENDING ?? 0;
        document.getElementById("analytics-decision-subtitle").textContent =
            `DECIDED (${decidedCount}) vs NEEDS_REVIEW (${reviewCount}) • Pending: ${pendingCount}`;

        charts.decision = new window.Chart(document.getElementById("chart-decision-distribution"), {
            type: "doughnut",
            data: {
                labels: ["DECIDED", "NEEDS_REVIEW"],
                datasets: [
                    {
                        data: [decidedCount, reviewCount],
                        backgroundColor: ["#22c55e", "#f59e0b"],
                        borderColor: "#0f172a",
                        borderWidth: 2,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { labels: { color: commonFontColor } } },
            },
        });

        // C. Priority Distribution
        destroyChart("priority");
        const prio = stats.predicted_priority_breakdown || {};
        charts.priority = new window.Chart(document.getElementById("chart-priority-distribution"), {
            type: "bar",
            data: {
                labels: ["Critical", "High", "Medium", "Low"],
                datasets: [
                    {
                        label: "Predicted Tickets",
                        data: [
                            prio.Critical ?? 0,
                            prio.High ?? 0,
                            prio.Medium ?? 0,
                            prio.Low ?? 0,
                        ],
                        backgroundColor: ["#ef4444", "#f97316", "#eab308", "#22c55e"],
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: commonFontColor }, grid: { color: gridColor } },
                    y: { beginAtZero: true, ticks: { precision: 0, color: commonFontColor }, grid: { color: gridColor } },
                },
            },
        });

        // D. Outcome Analytics (Correct vs Incorrect)
        destroyChart("outcome");
        const evaluated = stats.evaluated_outcomes ?? 0;
        const correct = stats.correct_outcomes ?? 0;
        const incorrect = Math.max(0, evaluated - correct);

        charts.outcome = new window.Chart(document.getElementById("chart-outcome-analytics"), {
            type: "bar",
            data: {
                labels: ["Correct Predictions", "Incorrect Predictions"],
                datasets: [
                    {
                        label: "Evaluated Outcomes",
                        data: [correct, incorrect],
                        backgroundColor: ["#22c55e", "#ef4444"],
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: commonFontColor }, grid: { color: gridColor } },
                    y: { beginAtZero: true, ticks: { precision: 0, color: commonFontColor }, grid: { color: gridColor } },
                },
            },
        });
    } catch (error) {
        errorEl.textContent = `Failed to load analytics: ${error.message}`;
        errorEl.classList.remove("hidden");
    }
}
