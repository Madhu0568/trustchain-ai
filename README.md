# TrustChain AI – Self-Auditing AI Decision Engine

**Problem Statement:** SNH-AI-05  
**Live Deployment (Railway):** https://trustchain-ai-production-c8505852.up.railway.app

## Project Overview

TrustChain AI is a self-auditing AI decision system for **Customer Support Ticket Auditing**. For every ticket, it predicts priority while building a persistent technical audit trail in SQLite containing:
- Extracted evidence and source provenance (`sources`, `evidence_items`)
- Contradictory evidence detection (`conflicts`)
- Missing and invalid field diagnostics (`missing_information`)
- Calibrated and audit-adjusted confidence estimation (`decisions`)
- Human-readable, ordered reasoning steps (`reasoning_steps`)
- NetworkX evidence relationship graphs
- Post-decision outcome tracking (`outcomes`)

> **Implementation Status (Phases 1–4 Complete):**
> - **Phase 1:** Project initialization, Flask app factory, SQLite health check.
> - **Phase 2:** Synthetic 360-ticket dataset, SQLite schema, idempotent initialization, CSV loader.
> - **Phase 3:** Evidence extraction (`evidence/extractor.py`), conflict detection (`evidence/conflict_detector.py`), missing/invalid info analysis (`evidence/missing_info.py`), NetworkX evidence graph (`evidence/graph.py`), Scikit-learn priority classifier with `CalibratedClassifierCV` (`ai_engine/`), confidence estimation, explainable reasoning, audit service (`audit/service.py`), and REST APIs.
> - **Phase 4:** Dark-navy frontend dashboard (`templates/index.html`, `static/css/style.css`, and ES modules in `static/js/`) featuring KPI overview, single/batch ticket analyzer with demo presets, searchable Audit Inspector (by Decision ID or Ticket ID), interactive zoom/pan SVG NetworkX Evidence Graph, Chart.js analytics, and post-decision outcome recording.

## Technology Stack

- **Language:** Python 3.11+
- **Backend & REST APIs:** Flask
- **Machine Learning:** Scikit-learn (`ColumnTransformer`, `Pipeline`, `TfidfVectorizer`, `RandomForestClassifier`, `LogisticRegression`, `GradientBoostingClassifier`, `CalibratedClassifierCV`, `joblib`)
- **Data Processing:** Pandas, NumPy
- **Evidence Relationships:** NetworkX
- **Database:** SQLite (`sqlite3`, foreign keys enabled)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (ES Modules), Chart.js (CDN)
- **Testing:** Pytest (22 automated tests)

## Project Structure

```text
trustchain-ai/
├── app/
│   ├── __init__.py             # Flask app factory, logging, JSON error handlers
│   ├── config.py               # Environment-aware config (DB, model, metrics paths)
│   └── routes.py               # Dashboard & REST API endpoints
├── ai_engine/
│   ├── artifacts/
│   │   ├── model_metrics.json  # Evaluation & calibration metrics
│   │   └── priority_model.joblib
│   ├── __init__.py
│   ├── confidence.py           # Calibrated + audit-adjusted confidence & NEEDS_REVIEW rules
│   ├── features.py             # Leakage-free input feature preparation
│   ├── predictor.py            # Model loading & probability inference
│   ├── reasoning.py            # Explainable step-by-step reasoning generator
│   ├── train.py                # CLI training entry point
│   └── trainer.py              # Scikit-learn training, comparison & calibration pipeline
├── audit/
│   ├── __init__.py
│   └── service.py              # Audit orchestration, search, graph & outcome tracking
├── data/
│   ├── .gitkeep
│   ├── generate_dataset.py     # Deterministic 360-ticket synthetic CSV generator
│   └── support_tickets.csv     # Synthetic customer support dataset
├── database/
│   ├── __init__.py
│   ├── db.py                   # SQLite connection helper, schema init, source seeding
│   ├── init_db.py              # CLI database initialization entry point
│   ├── load_data.py            # CLI CSV import entry point
│   ├── loader.py               # Validated CSV-to-SQLite importer
│   └── schema.sql              # SQLite DDL (8 tables + indexes)
├── evidence/
│   ├── __init__.py
│   ├── conflict_detector.py    # Cross-origin contradiction detection
│   ├── extractor.py            # Evidence & source provenance extraction
│   ├── graph.py                # NetworkX DiGraph builder & JSON serializer
│   └── missing_info.py         # Missing & invalid field analyzer
├── static/
│   ├── css/
│   │   └── style.css           # Dark-navy responsive dashboard stylesheet
│   └── js/
│       ├── analytics.js        # Chart.js model & audit analytics
│       ├── analyzer.js         # Single & batch ticket submission + presets
│       ├── api.js              # Fetch wrapper for Flask REST endpoints
│       ├── dashboard.js        # Overview KPIs & recent decisions
│       ├── decisions.js        # Searchable Audit Inspector & outcome recording
│       ├── graph.js            # Interactive zoom/pan SVG evidence graph
│       ├── main.js             # Navigation & cross-module coordinator
│       └── utils.js            # Escaping, badges & shared audit renderer
├── templates/
│   └── index.html              # Interactive TrustChain AI dashboard template
├── tests/
│   ├── __init__.py
│   ├── test_app.py             # Phase 1 Flask & SQLite connectivity tests
│   ├── test_database.py        # Phase 2 schema, FK, loader & edge-case tests
│   ├── test_phase3.py          # Phase 3 evidence, conflict, ML, confidence, API tests
│   └── test_phase4.py          # Phase 4 dashboard, static assets & search tests
├── .gitignore
├── requirements.txt
├── run.py
└── README.md
```

## Setup & Execution Commands (Windows PowerShell)

1. Navigate to the project directory and activate the virtual environment:
   ```powershell
   cd C:\Users\HP\.gemini\antigravity\scratch\trustchain-ai
   .\venv\Scripts\Activate.ps1
   ```
   *(If setting up a fresh clone, create the virtual environment first with `python -m venv venv`.)*

2. Install dependencies:
   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Initialize the SQLite database and import the synthetic dataset:
   ```powershell
   python -m database.init_db
   python -m database.load_data
   ```

4. Train and evaluate the ML decision model (generates `ai_engine/artifacts/priority_model.joblib` and `model_metrics.json`):
   ```powershell
   python -m ai_engine.train
   ```

5. Run the complete automated test suite (22 tests across Phases 1–4):
   ```powershell
   .\venv\Scripts\python.exe -m pytest -v
   ```

6. Start the Flask server locally:
   ```powershell
   python run.py
   ```
   Then open **`http://127.0.0.1:5000/`** in your browser.

## REST API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Interactive TrustChain AI Dashboard (`templates/index.html`) |
| `GET` | `/api/health` | Service and SQLite database connectivity check |
| `POST` | `/api/analyze` | Analyze one incoming ticket and persist its full audit trail |
| `POST` | `/api/batch-audit` | Analyze a batch of tickets (`{"tickets": [...]}`) |
| `GET` | `/api/decisions` | List/search decisions (supports `status`, `priority`, `q` by Decision ID or Ticket ID, `limit`, `offset`) |
| `GET` | `/api/decisions/<decision_id>` | Retrieve a complete decision and all persisted audit artifacts |
| `GET` | `/api/decisions/<decision_id>/graph` | Retrieve the NetworkX evidence relationship graph as JSON |
| `POST` | `/api/outcomes` | Record post-decision actual outcome and evaluate prediction correctness |
| `GET` | `/api/metrics` | Return ML evaluation metrics and live database audit statistics |
