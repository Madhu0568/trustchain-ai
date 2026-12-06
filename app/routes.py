"""Core and Phase 3 REST API routes for TrustChain AI."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, render_template, request

from ai_engine import ModelNotTrainedError
from audit import (
    DecisionNotFoundError,
    DuplicateTicketError,
    ValidationError,
    analyze_ticket,
    batch_audit,
    get_decision_detail,
    get_decision_graph,
    get_system_metrics,
    list_decisions,
    record_outcome,
)
from database import check_db_connection

main_bp = Blueprint("main", __name__)


@main_bp.get("/")
def index():
    """Render the landing page."""
    return render_template("index.html")


@main_bp.get("/api/health")
def health_check():
    """Return service and SQLite database connectivity status."""
    db_connected = check_db_connection()
    status_code = 200 if db_connected else 503
    payload = {
        "status": "ok" if db_connected else "degraded",
        "service": "TrustChain AI",
        "problem_statement": "SNH-AI-05",
        "phase": "Phase 4 - Interactive Frontend Dashboard & Visualizations",
        "database": {
            "engine": "sqlite",
            "connected": db_connected,
            "path": str(current_app.config["DATABASE"]),
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return jsonify(payload), status_code


@main_bp.post("/api/analyze")
def api_analyze_ticket():
    """Analyze a single customer support ticket and persist its full audit trail."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    try:
        result = analyze_ticket(
            payload=payload,
            db_path=current_app.config["DATABASE"],
            model_path=current_app.config["MODEL_PATH"],
        )
        return jsonify(result), 201
    except ValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except DuplicateTicketError as exc:
        return jsonify({"error": str(exc)}), 409
    except ModelNotTrainedError:
        current_app.logger.error("Model artifact missing during /api/analyze")
        return jsonify({"error": "ML model is not trained yet."}), 503
    except Exception:
        current_app.logger.exception("Unexpected error during /api/analyze")
        return jsonify({"error": "Failed to analyze ticket."}), 500


@main_bp.post("/api/batch-audit")
def api_batch_audit():
    """Analyze multiple tickets in one batch and return a summary report."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("tickets"), list):
        return jsonify({"error": "Request JSON must include a 'tickets' list."}), 400

    if not payload["tickets"]:
        return jsonify({"error": "The 'tickets' list cannot be empty."}), 400

    try:
        summary = batch_audit(
            tickets_list=payload["tickets"],
            db_path=current_app.config["DATABASE"],
            model_path=current_app.config["MODEL_PATH"],
        )
        return jsonify(summary), 200
    except ModelNotTrainedError:
        current_app.logger.error("Model artifact missing during /api/batch-audit")
        return jsonify({"error": "ML model is not trained yet."}), 503
    except Exception:
        current_app.logger.exception("Unexpected error during /api/batch-audit")
        return jsonify({"error": "Failed to run batch audit."}), 500


@main_bp.get("/api/decisions")
def api_list_decisions():
    """Retrieve stored decisions with optional status, priority, search filter, and pagination."""
    status = request.args.get("status")
    if status is not None and status not in {"PENDING", "DECIDED", "NEEDS_REVIEW", "OVERRIDDEN"}:
        return jsonify({"error": "Invalid 'status' filter."}), 400

    priority = request.args.get("priority")
    if priority is not None and priority not in {"Critical", "High", "Medium", "Low"}:
        return jsonify({"error": "Invalid 'priority' filter."}), 400

    search = request.args.get("q")

    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "'limit' and 'offset' must be integers."}), 400

    if limit < 1 or limit > 500 or offset < 0:
        return jsonify({"error": "'limit' must be 1..500 and 'offset' >= 0."}), 400

    try:
        data = list_decisions(
            db_path=current_app.config["DATABASE"],
            limit=limit,
            offset=offset,
            status=status,
            priority=priority,
            search=search,
        )
        return jsonify(data), 200
    except Exception:
        current_app.logger.exception("Unexpected error during /api/decisions")
        return jsonify({"error": "Failed to retrieve decisions."}), 500


@main_bp.get("/api/decisions/<int:decision_id>")
def api_get_decision(decision_id: int):
    """Retrieve a complete decision record and its audit trail."""
    try:
        record = get_decision_detail(
            decision_id=decision_id,
            db_path=current_app.config["DATABASE"],
        )
        return jsonify(record), 200
    except DecisionNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception:
        current_app.logger.exception("Unexpected error during /api/decisions/%s", decision_id)
        return jsonify({"error": "Failed to retrieve decision details."}), 500


@main_bp.get("/api/decisions/<int:decision_id>/graph")
def api_get_decision_graph(decision_id: int):
    """Return the NetworkX evidence relationship graph for a decision as JSON."""
    try:
        graph_json = get_decision_graph(
            decision_id=decision_id,
            db_path=current_app.config["DATABASE"],
        )
        return jsonify(graph_json), 200
    except DecisionNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception:
        current_app.logger.exception("Unexpected error during /api/decisions/%s/graph", decision_id)
        return jsonify({"error": "Failed to build evidence graph."}), 500


@main_bp.post("/api/outcomes")
def api_record_outcome():
    """Record the actual outcome of a previous decision."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400

    raw_decision_id = payload.get("decision_id")
    if raw_decision_id is None or isinstance(raw_decision_id, bool):
        return jsonify({"error": "Field 'decision_id' is required and must be an integer."}), 400

    try:
        decision_id = int(raw_decision_id)
    except (TypeError, ValueError):
        return jsonify({"error": "Field 'decision_id' must be an integer."}), 400

    actual_outcome = payload.get("actual_outcome")
    actual_priority = payload.get("actual_priority")

    try:
        outcome = record_outcome(
            decision_id=decision_id,
            actual_outcome=actual_outcome,
            actual_priority=actual_priority,
            db_path=current_app.config["DATABASE"],
        )
        return jsonify(outcome), 201
    except ValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except DecisionNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception:
        current_app.logger.exception("Unexpected error during /api/outcomes")
        return jsonify({"error": "Failed to record outcome."}), 500


@main_bp.get("/api/metrics")
def api_get_metrics():
    """Return saved ML evaluation metrics and live decision audit statistics."""
    try:
        metrics = get_system_metrics(
            db_path=current_app.config["DATABASE"],
            metrics_path=current_app.config["METRICS_PATH"],
        )
        return jsonify(metrics), 200
    except Exception:
        current_app.logger.exception("Unexpected error during /api/metrics")
        return jsonify({"error": "Failed to retrieve system metrics."}), 500
