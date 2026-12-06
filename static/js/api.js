/**
 * Centralized API communication layer for TrustChain AI Flask endpoints.
 */

async function requestJson(url, options = {}) {
    const config = {
        headers: {
            Accept: "application/json",
            ...(options.body ? { "Content-Type": "application/json" } : {}),
            ...(options.headers || {}),
        },
        ...options,
    };

    const response = await fetch(url, config);
    let data = null;
    try {
        data = await response.json();
    } catch {
        data = null;
    }

    if (!response.ok) {
        const message =
            (data && (data.error || data.message)) ||
            `Request failed with HTTP ${response.status}`;
        const err = new Error(message);
        err.status = response.status;
        err.payload = data;
        throw err;
    }
    return data;
}

export function fetchHealth() {
    return requestJson("/api/health");
}

export function fetchMetrics() {
    return requestJson("/api/metrics");
}

export function analyzeTicket(payload) {
    return requestJson("/api/analyze", {
        method: "POST",
        body: JSON.stringify(payload),
    });
}

export function runBatchAudit(tickets) {
    return requestJson("/api/batch-audit", {
        method: "POST",
        body: JSON.stringify({ tickets }),
    });
}

export function fetchDecisions({ limit = 15, offset = 0, status = "", priority = "", q = "" } = {}) {
    const params = new URLSearchParams();
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    if (status) params.set("status", status);
    if (priority) params.set("priority", priority);
    if (q) params.set("q", q);
    return requestJson(`/api/decisions?${params.toString()}`);
}

export function fetchDecisionDetail(decisionId) {
    return requestJson(`/api/decisions/${encodeURIComponent(decisionId)}`);
}

export function fetchDecisionGraph(decisionId) {
    return requestJson(`/api/decisions/${encodeURIComponent(decisionId)}/graph`);
}

export function submitOutcome(payload) {
    return requestJson("/api/outcomes", {
        method: "POST",
        body: JSON.stringify(payload),
    });
}
