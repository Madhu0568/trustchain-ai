/**
 * Interactive SVG NetworkX Evidence Graph viewer with zoom, pan, and node inspector.
 */

import { fetchDecisionGraph } from "./api.js";
import { escapeHtml } from "./utils.js";

const NODE_STYLES = {
    Ticket: { fill: "#083344", stroke: "#06b6d4", radius: 28 },
    Decision: { fill: "#172554", stroke: "#3b82f6", radius: 30 },
    Evidence: { fill: "#064e3b", stroke: "#10b981", radius: 24 },
    Source: { fill: "#2e1065", stroke: "#8b5cf6", radius: 24 },
    Conflict: { fill: "#450a0a", stroke: "#ef4444", radius: 26 },
};

const COLUMN_X = {
    Ticket: 110,
    Evidence: 330,
    Source: 560,
    Decision: 560,
    Conflict: 770,
};

function computeLayeredPositions(nodes) {
    const groups = {
        Ticket: [],
        Evidence: [],
        Source: [],
        Decision: [],
        Conflict: [],
    };
    nodes.forEach((node) => {
        const key = groups[node.node_type] ? node.node_type : "Evidence";
        groups[key].push(node);
    });

    const positions = new Map();
    const height = 460;

    Object.entries(groups).forEach(([type, list]) => {
        if (!list.length) return;
        const x = COLUMN_X[type] || 400;

        // Place Source in upper half and Decision in lower half of column 3 so they don't overlap
        if (type === "Source") {
            const step = 160 / (list.length + 1);
            list.forEach((node, i) => {
                positions.set(node.id, { x, y: 35 + step * (i + 1) });
            });
            return;
        }
        if (type === "Decision") {
            list.forEach((node, i) => {
                positions.set(node.id, { x, y: 310 + i * 70 });
            });
            return;
        }

        const spacing = height / (list.length + 1);
        list.forEach((node, i) => {
            positions.set(node.id, { x, y: spacing * (i + 1) });
        });
    });

    return positions;
}

function renderNodeDetails(node) {
    const detailsEl = document.getElementById("graph-node-details");
    const ignored = new Set(["id", "node_type", "label"]);
    const extras = Object.entries(node)
        .filter(([k, v]) => !ignored.has(k) && v !== null && v !== undefined)
        .map(
            ([k, v]) =>
                `<div><strong class="muted">${escapeHtml(k)}:</strong> ${escapeHtml(v)}</div>`
        )
        .join("");

    detailsEl.innerHTML = `
        <div><span class="badge badge-info">${escapeHtml(node.node_type)}</span></div>
        <div><strong>Label:</strong> ${escapeHtml(node.label)}</div>
        <div><strong>Node ID:</strong> <code>${escapeHtml(node.id)}</code></div>
        ${extras}
    `;
}

export function initGraphModule() {
    const input = document.getElementById("graph-decision-input");
    const loadBtn = document.getElementById("graph-load-btn");
    const zoomInBtn = document.getElementById("graph-zoom-in");
    const zoomOutBtn = document.getElementById("graph-zoom-out");
    const resetBtn = document.getElementById("graph-reset-view");
    const statsBadge = document.getElementById("graph-stats");
    const errorEl = document.getElementById("graph-error");
    const loadingEl = document.getElementById("graph-loading");
    const emptyEl = document.getElementById("graph-empty");
    const svg = document.getElementById("evidence-graph-svg");

    const transform = { x: 0, y: 0, scale: 1 };
    let viewportGroup = null;
    let isDragging = false;
    let dragStart = { x: 0, y: 0 };

    function applyTransform() {
        if (viewportGroup) {
            viewportGroup.setAttribute(
                "transform",
                `translate(${transform.x}, ${transform.y}) scale(${transform.scale})`
            );
        }
    }

    function resetTransform() {
        transform.x = 0;
        transform.y = 0;
        transform.scale = 1;
        applyTransform();
    }

    svg.addEventListener("wheel", (event) => {
        if (svg.classList.contains("hidden")) return;
        event.preventDefault();
        const delta = event.deltaY < 0 ? 1.12 : 0.9;
        transform.scale = Math.min(2.6, Math.max(0.45, transform.scale * delta));
        applyTransform();
    });

    svg.addEventListener("mousedown", (event) => {
        if (event.target.closest(".graph-node")) return;
        isDragging = true;
        dragStart = { x: event.clientX - transform.x, y: event.clientY - transform.y };
    });

    window.addEventListener("mousemove", (event) => {
        if (!isDragging) return;
        transform.x = event.clientX - dragStart.x;
        transform.y = event.clientY - dragStart.y;
        applyTransform();
    });

    window.addEventListener("mouseup", () => {
        isDragging = false;
    });

    zoomInBtn.addEventListener("click", () => {
        transform.scale = Math.min(2.6, transform.scale * 1.18);
        applyTransform();
    });

    zoomOutBtn.addEventListener("click", () => {
        transform.scale = Math.max(0.45, transform.scale * 0.85);
        applyTransform();
    });

    resetBtn.addEventListener("click", resetTransform);

    function renderGraph(graphData) {
        const nodes = graphData.nodes || [];
        const edges = graphData.edges || [];

        if (!nodes.length) {
            svg.classList.add("hidden");
            emptyEl.classList.remove("hidden");
            statsBadge.textContent = "Empty graph";
            return;
        }

        emptyEl.classList.add("hidden");
        svg.classList.remove("hidden");
        svg.setAttribute("viewBox", "0 0 900 480");
        svg.innerHTML = "";

        const ns = "http://www.w3.org/2000/svg";
        const defs = document.createElementNS(ns, "defs");
        const marker = document.createElementNS(ns, "marker");
        marker.setAttribute("id", "arrow-head");
        marker.setAttribute("viewBox", "0 0 10 10");
        marker.setAttribute("refX", "10");
        marker.setAttribute("refY", "5");
        marker.setAttribute("markerWidth", "6");
        marker.setAttribute("markerHeight", "6");
        marker.setAttribute("orient", "auto-start-reverse");
        const arrowPath = document.createElementNS(ns, "path");
        arrowPath.setAttribute("d", "M 0 1 L 10 5 L 0 9 z");
        arrowPath.setAttribute("fill", "#64748b");
        marker.appendChild(arrowPath);
        defs.appendChild(marker);
        svg.appendChild(defs);

        viewportGroup = document.createElementNS(ns, "g");
        svg.appendChild(viewportGroup);
        resetTransform();

        const positions = computeLayeredPositions(nodes);

        // Draw edges first
        edges.forEach((edge) => {
            const p1 = positions.get(edge.source);
            const p2 = positions.get(edge.target);
            if (!p1 || !p2) return;

            const dx = p2.x - p1.x;
            const dy = p2.y - p1.y;
            const dist = Math.hypot(dx, dy) || 1;
            const targetNode = nodes.find((n) => n.id === edge.target);
            const targetRadius = (NODE_STYLES[targetNode?.node_type]?.radius || 26) + 4;
            const endX = p2.x - (dx / dist) * targetRadius;
            const endY = p2.y - (dy / dist) * targetRadius;

            const isConflictEdge =
                edge.relationship === "HAS_CONFLICT" || edge.relationship === "CONFLICTS_WITH";

            const line = document.createElementNS(ns, "line");
            line.setAttribute("x1", String(p1.x));
            line.setAttribute("y1", String(p1.y));
            line.setAttribute("x2", String(endX));
            line.setAttribute("y2", String(endY));
            line.setAttribute("stroke", isConflictEdge ? "#ef4444" : "#475569");
            line.setAttribute("stroke-width", isConflictEdge ? "2" : "1.5");
            if (isConflictEdge) {
                line.setAttribute("stroke-dasharray", "5 4");
            }
            line.setAttribute("marker-end", "url(#arrow-head)");
            viewportGroup.appendChild(line);

            const label = document.createElementNS(ns, "text");
            label.setAttribute("x", String((p1.x + endX) / 2));
            label.setAttribute("y", String((p1.y + endY) / 2 - 5));
            label.setAttribute("fill", isConflictEdge ? "#fca5a5" : "#94a3b8");
            label.setAttribute("font-size", "9.5");
            label.setAttribute("text-anchor", "middle");
            label.textContent = edge.relationship || "";
            viewportGroup.appendChild(label);
        });

        // Draw nodes
        nodes.forEach((node) => {
            const pos = positions.get(node.id);
            if (!pos) return;

            const style = NODE_STYLES[node.node_type] || NODE_STYLES.Evidence;
            const g = document.createElementNS(ns, "g");
            g.setAttribute("class", "graph-node");
            g.setAttribute("transform", `translate(${pos.x}, ${pos.y})`);

            const circle = document.createElementNS(ns, "circle");
            circle.setAttribute("r", String(style.radius));
            circle.setAttribute("fill", style.fill);
            circle.setAttribute("stroke", style.stroke);
            circle.setAttribute("stroke-width", "2");
            g.appendChild(circle);

            const typeText = document.createElementNS(ns, "text");
            typeText.setAttribute("y", "-3");
            typeText.setAttribute("fill", style.stroke);
            typeText.setAttribute("font-size", "9");
            typeText.setAttribute("font-weight", "700");
            typeText.setAttribute("text-anchor", "middle");
            typeText.textContent = node.node_type;
            g.appendChild(typeText);

            const labelText = document.createElementNS(ns, "text");
            labelText.setAttribute("y", "11");
            labelText.setAttribute("fill", "#f1f5f9");
            labelText.setAttribute("font-size", "9.5");
            labelText.setAttribute("text-anchor", "middle");
            const rawLabel = String(node.label || node.id);
            labelText.textContent = rawLabel.length > 16 ? `${rawLabel.slice(0, 14)}..` : rawLabel;
            g.appendChild(labelText);

            g.addEventListener("click", () => {
                viewportGroup.querySelectorAll(".graph-node.selected").forEach((el) => {
                    el.classList.remove("selected");
                });
                g.classList.add("selected");
                renderNodeDetails(node);
            });

            viewportGroup.appendChild(g);
        });

        statsBadge.textContent = `Decision #${graphData.decision_id} • ${graphData.node_count} nodes • ${graphData.edge_count} edges`;
    }

    async function loadGraph(decisionId) {
        if (!decisionId || Number(decisionId) < 1) {
            errorEl.textContent = "Enter a valid positive Decision ID.";
            errorEl.classList.remove("hidden");
            return;
        }

        input.value = String(decisionId);
        errorEl.classList.add("hidden");
        loadingEl.classList.remove("hidden");

        try {
            const graphData = await fetchDecisionGraph(decisionId);
            renderGraph(graphData);
        } catch (error) {
            svg.classList.add("hidden");
            emptyEl.classList.remove("hidden");
            statsBadge.textContent = "Graph unavailable";
            errorEl.textContent = `Failed to load evidence graph: ${error.message}`;
            errorEl.classList.remove("hidden");
        } finally {
            loadingEl.classList.add("hidden");
        }
    }

    loadBtn.addEventListener("click", () => loadGraph(Number(input.value)));

    return { loadGraph };
}
