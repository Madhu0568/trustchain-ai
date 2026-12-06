"""Phase 4 tests for dashboard rendering, static JS/CSS assets, and decision query filters."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_engine import DEFAULT_DATASET_PATH, train_and_evaluate
from app import create_app


@pytest.fixture(scope="module")
def phase4_artifacts(tmp_path_factory):
    art_dir = tmp_path_factory.mktemp("phase4_ml")
    model_path = art_dir / "priority_model.joblib"
    metrics_path = art_dir / "model_metrics.json"
    train_and_evaluate(
        csv_path=DEFAULT_DATASET_PATH,
        model_path=model_path,
        metrics_path=metrics_path,
    )
    return model_path, metrics_path


@pytest.fixture()
def client(tmp_path: Path, phase4_artifacts):
    model_path, metrics_path = phase4_artifacts
    db_path = tmp_path / "phase4_test.db"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_path),
            "MODEL_PATH": str(model_path),
            "METRICS_PATH": str(metrics_path),
        }
    )
    with app.test_client() as test_client:
        yield test_client


def test_dashboard_html_and_static_assets_served(client):
    """Dashboard HTML and all modular CSS/JS files should be served with HTTP 200."""
    home = client.get("/")
    assert home.status_code == 200
    html = home.data.decode("utf-8")
    assert "TrustChain AI" in html
    assert "Self-Auditing AI Decision Engine" in html
    assert "SNH-AI-05" in html
    assert 'id="view-overview"' in html
    assert 'id="view-analyzer"' in html
    assert 'id="view-inspector"' in html
    assert 'id="view-graph"' in html
    assert 'id="view-analytics"' in html
    assert 'src="/static/js/main.js"' in html

    assets = [
        "/static/css/style.css",
        "/static/js/api.js",
        "/static/js/utils.js",
        "/static/js/dashboard.js",
        "/static/js/analyzer.js",
        "/static/js/decisions.js",
        "/static/js/graph.js",
        "/static/js/analytics.js",
        "/static/js/main.js",
    ]
    for asset_path in assets:
        resp = client.get(asset_path)
        assert resp.status_code == 200, f"Failed to serve {asset_path}"


def test_decisions_priority_and_ticket_search_filters(client):
    """GET /api/decisions should support priority and ticket_id search filters cleanly."""
    client.post(
        "/api/analyze",
        json={
            "ticket_id": "UI-SEARCH-ALPHA",
            "category": "Minor Complaint",
            "customer_message": "Small typo in email footer.",
            "reported_severity": "Low",
            "affected_users": 1,
            "system_status": "Operational",
            "transaction_failure_rate": 0.1,
            "source": "Enterprise Support Email",
        },
    )
    client.post(
        "/api/analyze",
        json={
            "ticket_id": "UI-SEARCH-BETA",
            "category": "Server Outage",
            "customer_message": "Primary production API cluster is unreachable globally.",
            "reported_severity": "Critical",
            "affected_users": 600,
            "system_status": "Outage",
            "transaction_failure_rate": 80.0,
            "source": "Automated Monitoring Alert",
        },
    )

    search_resp = client.get("/api/decisions?q=ALPHA")
    assert search_resp.status_code == 200
    search_data = search_resp.get_json()
    assert search_data["total"] == 1
    assert search_data["decisions"][0]["ticket_id"] == "UI-SEARCH-ALPHA"

    prio_resp = client.get("/api/decisions?priority=Low")
    assert prio_resp.status_code == 200
    assert all(d["predicted_priority"] == "Low" for d in prio_resp.get_json()["decisions"])

    invalid_prio = client.get("/api/decisions?priority=Ultra")
    assert invalid_prio.status_code == 400


def test_decision_id_and_ticket_id_search_and_batch_history_refresh(client):
    """Search should support numeric Decision ID, #Decision ID, Ticket ID, and reflect new batch results."""
    single_resp = client.post(
        "/api/analyze",
        json={
            "ticket_id": "TCKT-SINGLE-901",
            "category": "Minor Complaint",
            "customer_message": "Small typo in report footer.",
            "reported_severity": "Low",
            "affected_users": 1,
            "system_status": "Operational",
            "transaction_failure_rate": 0.1,
            "source": "Enterprise Support Email",
        },
    )
    assert single_resp.status_code == 201
    single_id = single_resp.get_json()["decision_id"]

    batch_resp = client.post(
        "/api/batch-audit",
        json={
            "tickets": [
                {
                    "ticket_id": "TCKT-BATCH-902",
                    "category": "Login Problem",
                    "customer_message": "SSO rejecting all enterprise logins.",
                    "reported_severity": "Critical",
                    "affected_users": 350,
                    "system_status": "Outage",
                    "transaction_failure_rate": 48.5,
                    "source": "Automated Monitoring Alert",
                },
                {
                    "ticket_id": "TCKT-BATCH-903",
                    "category": "Payment Failure",
                    "customer_message": "Payment server down for multiple customers.",
                    "reported_severity": "High",
                    "affected_users": 90,
                    "system_status": "Operational",
                    "transaction_failure_rate": 0.0,
                    "source": "Customer Portal",
                },
            ]
        },
    )
    assert batch_resp.status_code == 200
    batch_results = batch_resp.get_json()["results"]
    assert len(batch_results) == 2
    batch_ids = [r["decision_id"] for r in batch_results]

    # Default unfiltered history (page 0) must show newly created decisions at top
    history_resp = client.get("/api/decisions?limit=12&offset=0")
    assert history_resp.status_code == 200
    history_data = history_resp.get_json()
    assert history_data["total"] == 3
    returned_ids = [d["decision_id"] for d in history_data["decisions"]]
    assert returned_ids[0] == batch_ids[1]
    assert returned_ids[1] == batch_ids[0]
    assert single_id in returned_ids

    # Search by numeric Decision ID
    by_num = client.get(f"/api/decisions?q={batch_ids[0]}").get_json()
    assert any(d["decision_id"] == batch_ids[0] for d in by_num["decisions"])

    # Search by #Decision ID
    by_hash = client.get(f"/api/decisions?q=%23{batch_ids[1]}").get_json()
    assert by_hash["total"] == 1
    assert by_hash["decisions"][0]["decision_id"] == batch_ids[1]
    assert by_hash["decisions"][0]["ticket_id"] == "TCKT-BATCH-903"

    # Search by Ticket ID
    by_ticket = client.get("/api/decisions?q=TCKT-BATCH-902").get_json()
    assert by_ticket["total"] == 1
    assert by_ticket["decisions"][0]["decision_id"] == batch_ids[0]

    # Each decision can be opened individually via detail endpoint
    for did in batch_ids:
        detail = client.get(f"/api/decisions/{did}")
        assert detail.status_code == 200
        assert detail.get_json()["decision_id"] == did


def test_frontend_history_reset_placeholder_and_batch_view_details_present(client):
    """Frontend HTML/JS should advertise Decision+Ticket ID search, reset filters on analyze, and support batch View Details."""
    html = client.get("/").data.decode("utf-8")
    assert "Search by Decision ID (368, #368) or Ticket ID" in html

    decisions_js = client.get("/static/js/decisions.js").data.decode("utf-8")
    assert "resetFilters" in decisions_js

    main_js = client.get("/static/js/main.js").data.decode("utf-8")
    assert "decisionsController.resetFilters()" in main_js

    analyzer_js = client.get("/static/js/analyzer.js").data.decode("utf-8")
    assert "js-batch-view-detail" in analyzer_js
    assert "onOpenInspector" in analyzer_js

