"""Phase 3 tests covering evidence, conflicts, missing info, graph, ML, audit, and REST APIs."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_engine import (
    DEFAULT_DATASET_PATH,
    assess_confidence,
    generate_reasoning_steps,
    predict_ticket,
    train_and_evaluate,
)
from app import create_app
from audit import record_outcome
from database import get_connection, init_db
from evidence import (
    analyze_missing_information,
    build_decision_graph,
    detect_conflicts,
    extract_evidence,
    graph_to_json,
)


@pytest.fixture(scope="module")
def trained_artifacts(tmp_path_factory):
    """Train the ML pipeline once per test module in an isolated temp directory."""
    art_dir = tmp_path_factory.mktemp("ml_artifacts")
    model_path = art_dir / "priority_model.joblib"
    metrics_path = art_dir / "model_metrics.json"
    bundle, metrics = train_and_evaluate(
        csv_path=DEFAULT_DATASET_PATH,
        model_path=model_path,
        metrics_path=metrics_path,
    )
    return {
        "bundle": bundle,
        "metrics": metrics,
        "model_path": model_path,
        "metrics_path": metrics_path,
    }


@pytest.fixture()
def api_client(tmp_path: Path, trained_artifacts):
    """Create a Flask test client backed by isolated SQLite DB and trained artifacts."""
    db_path = tmp_path / "phase3_test.db"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_path),
            "MODEL_PATH": str(trained_artifacts["model_path"]),
            "METRICS_PATH": str(trained_artifacts["metrics_path"]),
        }
    )
    with app.test_client() as client:
        yield client, db_path


def test_evidence_extraction_and_source_provenance(tmp_path: Path):
    """extract_evidence should separate customer-reported and system-observed evidence with source reliability."""
    db_path = tmp_path / "ev_test.db"
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        ticket = {
            "customer_message": "Payment server is down; multiple customers cannot complete checkout.",
            "reported_severity": "Critical",
            "affected_users": 120,
            "system_status": "Operational",
            "transaction_failure_rate": 0.0,
            "source": "Enterprise Support Email",
        }
        items = extract_evidence(ticket, conn)
        assert len(items) == 5

        customer_ev = next(i for i in items if i.evidence_type == "customer_report")
        assert customer_ev.origin == "customer_reported"
        assert customer_ev.source_name == "Enterprise Support Email"
        assert customer_ev.reliability_score == pytest.approx(0.78)

        sys_ev = next(i for i in items if i.evidence_type == "system_telemetry")
        assert sys_ev.origin == "system_observed"
        assert sys_ev.source_name == "Automated Monitoring Alert"
        assert sys_ev.reliability_score == pytest.approx(0.95)
    finally:
        conn.close()


def test_conflict_detection_scenarios_and_no_missing_confusion(tmp_path: Path):
    """Conflict detector should catch contradictions without confusing missing fields for conflicts."""
    db_path = tmp_path / "conflict_test.db"
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        # Scenario 1 & 3: Payment outage + transaction failures vs Operational + 0.0% rate
        # Scenario 2: Multiple users claimed vs telemetry_affected_users = 0
        conflicting_ticket = {
            "customer_message": (
                "Payment server is down and multiple customers cannot complete transactions."
            ),
            "reported_severity": "Critical",
            "affected_users": 150,
            "telemetry_affected_users": 0,
            "system_status": "Operational",
            "transaction_failure_rate": 0.0,
            "source": "Customer Portal",
        }
        items = extract_evidence(conflicting_ticket, conn)
        conflicts = detect_conflicts(items)
        codes = {c.conflict_code for c in conflicts}
        assert "OUTAGE_VS_OPERATIONAL" in codes
        assert "TX_FAILURE_VS_ZERO_RATE" in codes
        assert "MULTI_USER_VS_ZERO_TELEMETRY_USERS" in codes
        assert len(conflicts) == len({(c.evidence_index_1, c.evidence_index_2, c.conflict_code) for c in conflicts})

        # Missing fields alone must NOT trigger conflicts
        missing_only_ticket = {
            "customer_message": "Payment server is down; multiple customers cannot complete checkout.",
            "reported_severity": None,
            "affected_users": None,
            "system_status": None,
            "transaction_failure_rate": None,
            "source": "Customer Portal",
        }
        missing_items = extract_evidence(missing_only_ticket, conn)
        assert detect_conflicts(missing_items) == []
    finally:
        conn.close()


def test_missing_and_invalid_information_detection():
    """analyze_missing_information should detect missing and invalid fields with importance."""
    ticket = {
        "category": "Payment Failure",
        "reported_severity": "Extreme",  # invalid
        "affected_users": -10,           # invalid
        "system_status": "",             # missing
        "transaction_failure_rate": None, # missing
    }
    findings = analyze_missing_information(ticket)
    by_field = {f.missing_field: f for f in findings}
    assert set(by_field.keys()) == {
        "reported_severity",
        "affected_users",
        "system_status",
        "transaction_failure_rate",
    }
    assert by_field["system_status"].importance == "High"
    assert by_field["system_status"].status == "missing"
    assert by_field["transaction_failure_rate"].importance == "High"
    assert by_field["affected_users"].status == "invalid"
    assert by_field["reported_severity"].status == "invalid"


def test_ml_training_prediction_confidence_and_reasoning(trained_artifacts, tmp_path: Path):
    """ML model, confidence audit, and explainable reasoning should work together deterministically."""
    metrics = trained_artifacts["metrics"]
    assert metrics["best_model_metrics"]["accuracy"] > 0.5
    assert "actual_outcome" not in metrics["input_features"]
    assert metrics["calibration"]["applied"] is True

    db_path = tmp_path / "ml_flow.db"
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        ticket = {
            "category": "Payment Failure",
            "customer_message": "Payment server is down and multiple customers cannot complete transactions.",
            "reported_severity": "Critical",
            "affected_users": 250,
            "system_status": "Operational",
            "transaction_failure_rate": 0.0,
            "source": "Social Media Mention",
        }
        ev = extract_evidence(ticket, conn)
        conflicts = detect_conflicts(ev)
        missing = analyze_missing_information(ticket)
        pred = predict_ticket(ticket, bundle=trained_artifacts["bundle"])
        conf = assess_confidence(pred, missing, conflicts, ev)

        assert pred.predicted_priority in {"Critical", "High", "Medium", "Low"}
        assert pred.used_calibrated is True
        assert pred.calibrated_probability is not None
        assert conf.conflict_penalty > 0
        assert conf.final_confidence <= conf.base_probability
        assert conf.decision_status == "NEEDS_REVIEW"

        steps = generate_reasoning_steps(ticket, ev, missing, conflicts, pred, conf)
        text_joined = "\n".join(s.step_description for s in steps)
        assert "[Observed Evidence]" in text_joined
        assert "[Conflict Analysis]" in text_joined
        assert "[Model Prediction]" in text_joined
        assert "[Rule-Based Conclusion]" in text_joined
    finally:
        conn.close()


def test_networkx_graph_generation():
    """NetworkX graph builder should include Ticket, Decision, Evidence, Source, and Conflict nodes."""
    sample_record = {
        "decision_id": 7,
        "ticket_id": "TCKT-GRAPH-1",
        "predicted_priority": "High",
        "confidence_score": 0.55,
        "decision_status": "NEEDS_REVIEW",
        "ticket": {"category": "Payment Failure", "reported_severity": "Critical"},
        "evidence_items": [
            {
                "evidence_id": 10,
                "evidence_text": "Payment server down",
                "evidence_type": "customer_report",
                "source_id": 4,
                "source_name": "Customer Portal",
                "source_type": "customer_channel",
                "reliability_score": 0.75,
            },
            {
                "evidence_id": 11,
                "evidence_text": "Monitoring operational",
                "evidence_type": "system_telemetry",
                "source_id": 1,
                "source_name": "Automated Monitoring Alert",
                "source_type": "telemetry",
                "reliability_score": 0.95,
            },
        ],
        "conflicts": [
            {
                "conflict_id": 3,
                "evidence_id_1": 10,
                "evidence_id_2": 11,
                "conflict_description": "Customer report conflicts with monitoring",
            }
        ],
    }
    graph = build_decision_graph(sample_record)
    payload = graph_to_json(graph, decision_id=7)

    node_types = {n["node_type"] for n in payload["nodes"]}
    assert node_types == {"Ticket", "Decision", "Evidence", "Source", "Conflict"}
    relationships = {e["relationship"] for e in payload["edges"]}
    assert {
        "EVALUATED_AS",
        "HAS_EVIDENCE",
        "SUPPORTS_ANALYSIS",
        "PROVIDED_BY",
        "HAS_CONFLICT",
        "CONFLICTS_WITH",
    }.issubset(relationships)


def test_rest_api_end_to_end_analyze_audit_graph_outcome_metrics(api_client):
    """All Phase 3 REST endpoints should function end-to-end and enforce validation/duplicates."""
    client, db_path = api_client

    # 1. Analyze normal ticket
    normal_resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "API-NORM-1",
            "category": "Minor Complaint",
            "customer_message": "Small typo in the monthly summary email footer.",
            "reported_severity": "Low",
            "affected_users": 1,
            "system_status": "Operational",
            "transaction_failure_rate": 0.1,
            "source": "Enterprise Support Email",
        },
    )
    assert normal_resp.status_code == 201
    normal_data = normal_resp.get_json()
    assert normal_data["ticket_id"] == "API-NORM-1"
    assert normal_data["conflicts"] == []
    assert normal_data["missing_information"] == []
    assert len(normal_data["reasoning_steps"]) >= 5

    # Duplicate prevention (409)
    dup_resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "API-NORM-1",
            "category": "Minor Complaint",
            "customer_message": "Duplicate submission",
        },
    )
    assert dup_resp.status_code == 409

    # 2. Analyze conflicting ticket
    conflict_resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "API-CONF-1",
            "category": "Payment Failure",
            "customer_message": "Payment server is down; multiple customers cannot complete checkout.",
            "reported_severity": "Critical",
            "affected_users": 210,
            "system_status": "Operational",
            "transaction_failure_rate": 0.0,
            "source": "Customer Portal",
        },
    )
    assert conflict_resp.status_code == 201
    conflict_data = conflict_resp.get_json()
    assert conflict_data["decision_status"] == "NEEDS_REVIEW"
    assert len(conflict_data["conflicts"]) >= 1
    conflict_decision_id = conflict_data["decision_id"]

    # 3. Analyze ticket with missing information
    missing_resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "API-MISS-1",
            "category": "Server Outage",
            "customer_message": "Dashboard appears unreachable from our office.",
            "source": "Live Chat",
        },
    )
    assert missing_resp.status_code == 201
    missing_data = missing_resp.get_json()
    assert len(missing_data["missing_information"]) == 4
    assert missing_data["decision_status"] == "NEEDS_REVIEW"

    # 4. Batch audit
    batch_resp = client.post(
        "/api/batch-audit",
        json={
            "tickets": [
                {
                    "ticket_id": "API-BATCH-1",
                    "category": "Login Problem",
                    "customer_message": "SSO rejecting all enterprise logins.",
                    "reported_severity": "Critical",
                    "affected_users": 400,
                    "system_status": "Outage",
                    "transaction_failure_rate": 45.0,
                    "source": "Automated Monitoring Alert",
                },
                {
                    "ticket_id": "API-NORM-1",  # duplicate
                    "category": "Minor Complaint",
                    "customer_message": "Duplicate in batch",
                },
                {
                    "ticket_id": "API-BAD-1",
                    # missing category -> validation error
                    "customer_message": "No category provided",
                },
            ]
        },
    )
    assert batch_resp.status_code == 200
    batch_data = batch_resp.get_json()
    assert batch_data["total"] == 3
    assert batch_data["analyzed"] == 1
    assert batch_data["skipped_duplicates"] == 1
    assert batch_data["failed"] == 1

    # 5. GET /api/decisions and GET /api/decisions/<id>
    list_resp = client.get("/api/decisions")
    assert list_resp.status_code == 200
    assert list_resp.get_json()["total"] == 4

    detail_resp = client.get(f"/api/decisions/{conflict_decision_id}")
    assert detail_resp.status_code == 200
    detail_data = detail_resp.get_json()
    assert detail_data["decision_id"] == conflict_decision_id
    assert len(detail_data["source_provenance"]) >= 1

    # 6. GET /api/decisions/<id>/graph
    graph_resp = client.get(f"/api/decisions/{conflict_decision_id}/graph")
    assert graph_resp.status_code == 200
    graph_data = graph_resp.get_json()
    assert graph_data["decision_id"] == conflict_decision_id
    assert any(n["node_type"] == "Conflict" for n in graph_data["nodes"])

    # 7. POST /api/outcomes (preserves original decision record)
    original_priority = conflict_data["predicted_priority"]
    original_conf = conflict_data["confidence_score"]
    outcome_resp = client.post(
        "/api/outcomes",
        json={
            "decision_id": conflict_decision_id,
            "actual_outcome": "False Alarm - Monitoring Accurate",
            "actual_priority": original_priority,
        },
    )
    assert outcome_resp.status_code == 201
    outcome_data = outcome_resp.get_json()
    assert outcome_data["prediction_correct"] is True

    # Verify original decision fields were preserved
    conn = get_connection(db_path)
    try:
        dec_row = conn.execute(
            "SELECT predicted_priority, confidence_score, decision_status FROM decisions WHERE decision_id = ?;",
            (conflict_decision_id,),
        ).fetchone()
        assert dec_row["predicted_priority"] == original_priority
        assert dec_row["confidence_score"] == original_conf
        assert dec_row["decision_status"] == "NEEDS_REVIEW"
    finally:
        conn.close()

    # 8. GET /api/metrics
    metrics_resp = client.get("/api/metrics")
    assert metrics_resp.status_code == 200
    metrics_data = metrics_resp.get_json()
    assert metrics_data["model_metrics"] is not None
    assert metrics_data["decision_statistics"]["analyzed_decisions"] == 4
    assert metrics_data["decision_statistics"]["evaluated_outcomes"] == 1
    assert metrics_data["decision_statistics"]["live_outcome_accuracy"] == 1.0

    # 9. Invalid inputs & 404 checks
    assert client.post("/api/analyze", json={}).status_code == 400
    assert client.post("/api/batch-audit", json={"tickets": []}).status_code == 400
    assert client.get("/api/decisions/999999").status_code == 404
    assert client.get("/api/decisions/999999/graph").status_code == 404
    assert (
        client.post(
            "/api/outcomes",
            json={"decision_id": 999999, "actual_outcome": "Resolved"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/outcomes",
            json={"decision_id": conflict_decision_id, "actual_outcome": ""},
        ).status_code
        == 400
    )

    # Also check direct service record_outcome helper works cleanly
    direct = record_outcome(
        decision_id=normal_data["decision_id"],
        actual_outcome="Standard Queue Resolution",
        actual_priority="Low",
        db_path=db_path,
    )
    assert direct["decision_id"] == normal_data["decision_id"]


def test_all_conflict_rules_phrase_detection_and_no_self_conflict(tmp_path: Path):
    """Verify all conflict rules, decoupled payment-error phrasing, and telemetry origin isolation."""
    db_path = tmp_path / "conflict_rules.db"
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        # 1. Overlapping customer_report + reported_severity against Operational should NOT double-emit
        overlap_ticket = {
            "customer_message": "Payment server is down; multiple customers cannot complete checkout.",
            "reported_severity": "Critical",
            "affected_users": 180,
            "system_status": "Operational",
            "transaction_failure_rate": 5.0,
            "source": "Customer Portal",
        }
        overlap_ev = extract_evidence(overlap_ticket, conn)
        overlap_conflicts = detect_conflicts(overlap_ev)
        assert [c.conflict_code for c in overlap_conflicts] == ["OUTAGE_VS_OPERATIONAL"]

        # 2. HIGH_SEV_VS_OPERATIONAL still fires when customer_message has no outage phrase
        sev_only_ticket = {
            "customer_message": "Billing inquiry regarding subscription renewal.",
            "reported_severity": "Critical",
            "system_status": "Operational",
            "source": "Customer Portal",
        }
        sev_conflicts = detect_conflicts(extract_evidence(sev_only_ticket, conn))
        assert [c.conflict_code for c in sev_conflicts] == ["HIGH_SEV_VS_OPERATIONAL"]

        # 3. Decoupled payment error phrase ("declining with gateway errors") triggers TX_FAILURE_VS_ZERO_RATE
        declined_ticket = {
            "customer_message": "Checkout payments are declining with gateway errors.",
            "transaction_failure_rate": 0.0,
            "source": "Customer Portal",
        }
        declined_conflicts = detect_conflicts(extract_evidence(declined_ticket, conn))
        assert [c.conflict_code for c in declined_conflicts] == ["TX_FAILURE_VS_ZERO_RATE"]

        # 4. False positive reduction: "not down" / "slowing down" should NOT trigger OUTAGE_VS_OPERATIONAL
        non_outage_ticket = {
            "customer_message": "Portal is not down, just slowing down slightly on export.",
            "system_status": "Operational",
            "source": "Customer Portal",
        }
        assert detect_conflicts(extract_evidence(non_outage_ticket, conn)) == []

        # 5. MULTI_USER_VS_ZERO_USERS and OUTAGE_VS_LOW_TX_RATE
        multi_zero_ticket = {
            "customer_message": "Checkout is failing for multiple customers across our storefront.",
            "affected_users": 0,
            "transaction_failure_rate": 0.5,
            "source": "Customer Portal",
        }
        mz_codes = {c.conflict_code for c in detect_conflicts(extract_evidence(multi_zero_ticket, conn))}
        assert mz_codes == {"MULTI_USER_VS_ZERO_USERS", "OUTAGE_VS_LOW_TX_RATE"}

        # 6. REPORTED_USERS_VS_ZERO_TELEMETRY
        tel_zero_ticket = {
            "customer_message": "Checkout timeout observed.",
            "affected_users": 25,
            "telemetry_affected_users": 0,
            "source": "Customer Portal",
        }
        assert [c.conflict_code for c in detect_conflicts(extract_evidence(tel_zero_ticket, conn))] == [
            "REPORTED_USERS_VS_ZERO_TELEMETRY"
        ]

        # 7. LOW_SEV_VS_SYSTEM_DEGRADATION and LOW_SEV_VS_HIGH_TX_RATE
        low_sev_ticket = {
            "customer_message": "Minor glitch noticed.",
            "reported_severity": "Low",
            "system_status": "Outage",
            "transaction_failure_rate": 42.0,
            "source": "Customer Portal",
        }
        low_codes = {c.conflict_code for c in detect_conflicts(extract_evidence(low_sev_ticket, conn))}
        assert low_codes == {"LOW_SEV_VS_SYSTEM_DEGRADATION", "LOW_SEV_VS_HIGH_TX_RATE"}

        # 8. Telemetry-sourced ticket must NOT self-conflict against monitoring
        telemetry_ticket = {
            "customer_message": "Automated check: payment endpoint failing for multiple users.",
            "reported_severity": "Critical",
            "affected_users": 0,
            "system_status": "Operational",
            "transaction_failure_rate": 0.0,
            "source": "Automated Monitoring Alert",
        }
        tel_ev = extract_evidence(telemetry_ticket, conn)
        assert all(ev.origin == "system_observed" for ev in tel_ev)
        assert detect_conflicts(tel_ev) == []
    finally:
        conn.close()


def test_boolean_nan_inf_validation_and_persisted_invalid_status(api_client):
    """Reject booleans, treat NaN as missing, +-inf as invalid, and persist invalid status via API."""
    # Direct missing_info checks for bool, NaN, and +-inf
    findings = analyze_missing_information(
        {
            "category": "Payment Failure",
            "reported_severity": float("nan"),
            "affected_users": True,
            "system_status": "nan",
            "transaction_failure_rate": float("inf"),
        }
    )
    by_field = {f.missing_field: f for f in findings}
    assert by_field["reported_severity"].status == "missing"
    assert by_field["system_status"].status == "missing"
    assert by_field["affected_users"].status == "invalid"
    assert by_field["transaction_failure_rate"].status == "invalid"

    neg_inf = analyze_missing_information(
        {
            "category": "Payment Failure",
            "reported_severity": "High",
            "affected_users": 10,
            "system_status": "Operational",
            "transaction_failure_rate": float("-inf"),
        }
    )
    assert len(neg_inf) == 1 and neg_inf[0].status == "invalid"

    # End-to-end API persistence & reload of invalid fields
    client, _ = api_client
    resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "API-INVALID-1",
            "category": "Minor Complaint",
            "customer_message": "Footer typo observed.",
            "reported_severity": "Low",
            "affected_users": True,
            "system_status": "Operational",
            "transaction_failure_rate": 0.1,
            "source": "Enterprise Support Email",
        },
    )
    assert resp.status_code == 201
    created = resp.get_json()
    assert created["decision_status"] == "NEEDS_REVIEW"
    assert created["missing_information_details"][0]["missing_field"] == "affected_users"
    assert created["missing_information_details"][0]["status"] == "invalid"

    reloaded = client.get(f"/api/decisions/{created['decision_id']}").get_json()
    assert reloaded["missing_information"][0]["missing_field"] == "affected_users"
    assert reloaded["missing_information"][0]["status"] == "invalid"
    assert "invalid field value(s)" in reloaded["reasoning_steps"][-1]["step_description"]


def test_confidence_bounds_unique_sources_and_review_triggers(tmp_path: Path):
    """Verify confidence bounds, unique-source reliability, and all NEEDS_REVIEW triggers."""
    from ai_engine.confidence import REVIEW_CONFIDENCE_THRESHOLD
    from ai_engine.predictor import PredictionResult
    from evidence.conflict_detector import DetectedConflict
    from evidence.extractor import ExtractedEvidence
    from evidence.missing_info import MissingFieldInfo

    # 1. Unique-source reliability weighting: 3 items from Social Media Mention = same mean as 1 item
    ev_one = [
        ExtractedEvidence("msg", "customer_report", "Social Media Mention", "public_channel", 0.45, "customer_reported"),
        ExtractedEvidence("ok", "system_telemetry", "Automated Monitoring Alert", "telemetry", 0.95, "system_observed"),
        ExtractedEvidence("rate", "transaction_telemetry", "API Webhook", "telemetry", 0.90, "system_observed"),
    ]
    ev_three = [
        *ev_one,
        ExtractedEvidence("sev", "reported_severity", "Social Media Mention", "public_channel", 0.45, "customer_reported"),
        ExtractedEvidence("usr", "affected_users_metric", "Social Media Mention", "public_channel", 0.45, "customer_reported"),
    ]
    high_pred = PredictionResult("High", {"High": 0.90}, {"High": 0.90}, 0.90, 0.90, True, "rf")
    c_one = assess_confidence(high_pred, [], [], ev_one)
    c_three = assess_confidence(high_pred, [], [], ev_three)
    assert c_one.mean_source_reliability == pytest.approx(c_three.mean_source_reliability)
    assert c_one.reliability_penalty == pytest.approx(c_three.reliability_penalty)

    # 2. Lower bound never exceeds base_probability even when base_prob < 0.05
    tiny_pred = PredictionResult("Low", {"Low": 0.03}, {"Low": 0.03}, 0.03, 0.03, True, "rf")
    extreme_missing = [
        MissingFieldInfo("system_status", "High", "r", "missing"),
        MissingFieldInfo("transaction_failure_rate", "High", "r", "missing"),
        MissingFieldInfo("affected_users", "High", "r", "missing"),
        MissingFieldInfo("reported_severity", "Medium", "r", "missing"),
    ]
    extreme_conflicts = [
        DetectedConflict(0, 1, "c1", "C1", "g1"),
        DetectedConflict(0, 2, "c2", "C2", "g2"),
        DetectedConflict(1, 2, "c3", "C3", "g3"),
    ]
    bounded = assess_confidence(tiny_pred, extreme_missing, extreme_conflicts, ev_one)
    assert 0.0 <= bounded.final_confidence <= bounded.base_probability <= 1.0

    # 3. Duplicate contradiction group is penalized only once
    dup_group_conflicts = [
        DetectedConflict(0, 1, "c1", "C1", "status_contradiction:1"),
        DetectedConflict(2, 1, "c2", "C2", "status_contradiction:1"),
    ]
    dedup_conf = assess_confidence(high_pred, [], dup_group_conflicts, ev_one)
    assert dedup_conf.conflict_penalty == pytest.approx(0.18)

    # 4. Independent NEEDS_REVIEW triggers (each >= 0.65 confidence where applicable)
    # 4a. Conflicts > 0 with final_confidence >= 0.65
    high_conf_conflict = assess_confidence(
        PredictionResult("High", {"High": 0.95}, {"High": 0.95}, 0.95, 0.95, True, "rf"),
        [],
        [DetectedConflict(0, 1, "c1", "C1", "g1")],
        [ExtractedEvidence("ok", "system_telemetry", "Automated Monitoring Alert", "telemetry", 0.95, "system_observed")],
    )
    assert high_conf_conflict.final_confidence >= REVIEW_CONFIDENCE_THRESHOLD
    assert high_conf_conflict.decision_status == "NEEDS_REVIEW"

    # 4b. High missing >= 2 with final_confidence >= 0.65
    two_missing = [
        MissingFieldInfo("system_status", "High", "r", "missing"),
        MissingFieldInfo("affected_users", "High", "r", "missing"),
    ]
    high_conf_missing = assess_confidence(
        PredictionResult("High", {"High": 0.92}, {"High": 0.92}, 0.92, 0.92, True, "rf"),
        two_missing,
        [],
        [ExtractedEvidence("ok", "system_telemetry", "Automated Monitoring Alert", "telemetry", 0.95, "system_observed")],
    )
    assert high_conf_missing.final_confidence >= REVIEW_CONFIDENCE_THRESHOLD
    assert high_conf_missing.decision_status == "NEEDS_REVIEW"

    # 4c. Single invalid field with final_confidence >= 0.65
    one_invalid = [MissingFieldInfo("reported_severity", "Medium", "r", "invalid")]
    high_conf_invalid = assess_confidence(
        PredictionResult("Low", {"Low": 0.92}, {"Low": 0.92}, 0.92, 0.92, True, "rf"),
        one_invalid,
        [],
        [ExtractedEvidence("ok", "system_telemetry", "Automated Monitoring Alert", "telemetry", 0.95, "system_observed")],
    )
    assert high_conf_invalid.final_confidence >= REVIEW_CONFIDENCE_THRESHOLD
    assert high_conf_invalid.decision_status == "NEEDS_REVIEW"

    # 4d. Low confidence (< 0.65) alone with zero conflicts/missing
    low_conf = assess_confidence(
        PredictionResult("Medium", {"Medium": 0.55}, {"Medium": 0.55}, 0.55, 0.55, True, "rf"),
        [],
        [],
        [ExtractedEvidence("ok", "system_telemetry", "Automated Monitoring Alert", "telemetry", 0.95, "system_observed")],
    )
    assert low_conf.final_confidence < REVIEW_CONFIDENCE_THRESHOLD
    assert low_conf.decision_status == "NEEDS_REVIEW"

    # 5. Reasoning step ordering and numerical formatting consistency
    steps = generate_reasoning_steps(
        {"category": "Payment Failure"},
        ev_one,
        one_invalid,
        [],
        high_pred,
        high_conf_invalid,
    )
    assert [s.step_order for s in steps] == list(range(1, len(steps) + 1))
    descriptions = "\n".join(s.step_description for s in steps)
    assert "[Missing Information]" in descriptions
    assert "[Confidence Audit]" in descriptions
    assert f"{high_conf_invalid.final_confidence:.3f}" in descriptions
    assert "invalid field value(s)" in steps[-1].step_description

