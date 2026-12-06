"""NetworkX evidence relationship graph builder for TrustChain AI."""

from __future__ import annotations

from typing import Any, Dict, Mapping

import networkx as nx


def build_decision_graph(decision_record: Mapping[str, Any]) -> nx.DiGraph:
    """Build a directed NetworkX graph linking Ticket, Decision, Evidence, Sources, and Conflicts."""
    graph = nx.DiGraph()

    ticket_id = str(decision_record["ticket_id"])
    decision_id = int(decision_record["decision_id"])

    ticket_node = f"ticket:{ticket_id}"
    decision_node = f"decision:{decision_id}"

    ticket_info = decision_record.get("ticket", {})
    graph.add_node(
        ticket_node,
        node_type="Ticket",
        label=ticket_id,
        category=ticket_info.get("category"),
        reported_severity=ticket_info.get("reported_severity"),
    )

    graph.add_node(
        decision_node,
        node_type="Decision",
        label=f"Decision #{decision_id}",
        predicted_priority=decision_record.get("predicted_priority"),
        confidence_score=decision_record.get("confidence_score"),
        decision_status=decision_record.get("decision_status"),
    )

    graph.add_edge(ticket_node, decision_node, relationship="EVALUATED_AS")

    seen_sources: set[int] = set()
    for ev in decision_record.get("evidence_items", []):
        ev_id = int(ev["evidence_id"])
        src_id = int(ev["source_id"])
        ev_node = f"evidence:{ev_id}"
        src_node = f"source:{src_id}"

        graph.add_node(
            ev_node,
            node_type="Evidence",
            label=f"{ev['evidence_type']} (#{ev_id})",
            evidence_type=ev["evidence_type"],
            evidence_text=ev["evidence_text"],
        )

        if src_id not in seen_sources:
            seen_sources.add(src_id)
            graph.add_node(
                src_node,
                node_type="Source",
                label=ev.get("source_name", f"Source #{src_id}"),
                source_type=ev.get("source_type"),
                reliability_score=ev.get("reliability_score"),
            )

        graph.add_edge(ticket_node, ev_node, relationship="HAS_EVIDENCE")
        graph.add_edge(ev_node, decision_node, relationship="SUPPORTS_ANALYSIS")
        graph.add_edge(ev_node, src_node, relationship="PROVIDED_BY")

    for conflict in decision_record.get("conflicts", []):
        c_id = int(conflict["conflict_id"])
        c_node = f"conflict:{c_id}"
        ev1_node = f"evidence:{int(conflict['evidence_id_1'])}"
        ev2_node = f"evidence:{int(conflict['evidence_id_2'])}"

        graph.add_node(
            c_node,
            node_type="Conflict",
            label=f"Conflict #{c_id}",
            conflict_description=conflict["conflict_description"],
        )

        graph.add_edge(decision_node, c_node, relationship="HAS_CONFLICT")
        if graph.has_node(ev1_node):
            graph.add_edge(c_node, ev1_node, relationship="CONFLICTS_WITH")
        if graph.has_node(ev2_node):
            graph.add_edge(c_node, ev2_node, relationship="CONFLICTS_WITH")

    return graph


def graph_to_json(graph: nx.DiGraph, decision_id: int) -> Dict[str, Any]:
    """Serialize a NetworkX DiGraph into JSON-compatible nodes and edges."""
    nodes = []
    for node_id, attrs in graph.nodes(data=True):
        nodes.append({"id": node_id, **attrs})

    edges = []
    for source, target, attrs in graph.edges(data=True):
        edges.append({"source": source, "target": target, **attrs})

    return {
        "decision_id": decision_id,
        "directed": graph.is_directed(),
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "nodes": nodes,
        "edges": edges,
    }
