/**
 * Application entry point and navigation coordinator for TrustChain AI.
 */

import { refreshAnalytics } from "./analytics.js";
import { initAnalyzer } from "./analyzer.js";
import { refreshDashboard, refreshHealth } from "./dashboard.js";
import { initDecisionsModule } from "./decisions.js";
import { initGraphModule } from "./graph.js";

const VIEW_META = {
    overview: {
        title: "Dashboard Overview",
        subtitle: "Real-time audit telemetry, priority distribution, and model governance metrics",
    },
    analyzer: {
        title: "Ticket Analyzer",
        subtitle: "Submit single or batch support tickets to run ML classification and self-auditing",
    },
    inspector: {
        title: "Decision Audit Inspector",
        subtitle: "Search decisions, inspect evidence provenance & reasoning, and record post-decision outcomes",
    },
    graph: {
        title: "Interactive Evidence Graph",
        subtitle: "Explore NetworkX relationships across tickets, evidence, sources, decisions, and conflicts",
    },
    analytics: {
        title: "Analytics & Metrics",
        subtitle: "Scikit-learn evaluation benchmarks, decision distributions, and live outcome accuracy",
    },
};

document.addEventListener("DOMContentLoaded", async () => {
    const sidebar = document.getElementById("sidebar");
    const mobileToggle = document.getElementById("mobile-nav-toggle");
    const viewTitle = document.getElementById("view-title");
    const viewSubtitle = document.getElementById("view-subtitle");

    function switchView(viewName) {
        document.querySelectorAll(".nav-item").forEach((item) => {
            item.classList.toggle("active", item.dataset.view === viewName);
        });
        document.querySelectorAll(".view-section").forEach((sec) => {
            sec.classList.toggle("active", sec.id === `view-${viewName}`);
        });
        const meta = VIEW_META[viewName] || VIEW_META.overview;
        viewTitle.textContent = meta.title;
        viewSubtitle.textContent = meta.subtitle;
        sidebar.classList.remove("open");

        if (viewName === "analytics") {
            refreshAnalytics();
        }
    }

    mobileToggle.addEventListener("click", () => {
        sidebar.classList.toggle("open");
    });

    document.querySelectorAll(".nav-item").forEach((btn) => {
        btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    const graphController = initGraphModule();

    const openGraphForDecision = async (decisionId) => {
        switchView("graph");
        await graphController.loadGraph(decisionId);
    };

    let decisionsController;

    const refreshAllData = async () => {
        await refreshHealth();
        const metricsData = await refreshDashboard({
            onInspectDecision: (decisionId) => {
                switchView("inspector");
                decisionsController.inspectDecision(decisionId);
            },
        });
        await decisionsController.loadDecisionsList();
        if (document.getElementById("view-analytics").classList.contains("active")) {
            await refreshAnalytics(metricsData);
        }
    };

    decisionsController = initDecisionsModule({
        onOpenGraph: openGraphForDecision,
        onOutcomeRecorded: async () => {
            const metricsData = await refreshDashboard({
                onInspectDecision: (decisionId) => {
                    switchView("inspector");
                    decisionsController.inspectDecision(decisionId);
                },
            });
            await refreshAnalytics(metricsData);
        },
    });

    initAnalyzer({
        onAnalyzed: async (result) => {
            if (result?.decision_id) {
                decisionsController.cacheAnalysisResult(result);
            } else if (Array.isArray(result?.results)) {
                result.results.forEach((item) => decisionsController.cacheAnalysisResult(item));
            }
            decisionsController.resetFilters();
            await refreshAllData();
        },
        onOpenInspector: (decisionId, fullResult) => {
            switchView("inspector");
            decisionsController.inspectDecision(decisionId, fullResult);
        },
        onOpenGraph: openGraphForDecision,
    });

    document.getElementById("overview-view-all-btn").addEventListener("click", () => {
        switchView("inspector");
    });

    document.getElementById("global-refresh-btn").addEventListener("click", refreshAllData);

    await refreshAllData();
});
