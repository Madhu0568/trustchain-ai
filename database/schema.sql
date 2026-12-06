-- TrustChain AI (SNH-AI-05) SQLite Schema - Phase 2
-- Foreign key constraints must be enabled per connection via PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    customer_message TEXT,
    category TEXT NOT NULL,
    reported_severity TEXT CHECK (
        reported_severity IS NULL
        OR reported_severity IN ('Critical', 'High', 'Medium', 'Low')
    ),
    affected_users INTEGER CHECK (
        affected_users IS NULL OR affected_users >= 0
    ),
    system_status TEXT CHECK (
        system_status IS NULL
        OR system_status IN ('Operational', 'Degraded', 'Outage', 'Intermittent')
    ),
    transaction_failure_rate REAL CHECK (
        transaction_failure_rate IS NULL
        OR (transaction_failure_rate >= 0.0 AND transaction_failure_rate <= 100.0)
    ),
    source TEXT,
    actual_priority TEXT CHECK (
        actual_priority IS NULL
        OR actual_priority IN ('Critical', 'High', 'Medium', 'Low')
    ),
    actual_outcome TEXT,
    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sources (
    source_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL,
    reliability_score REAL NOT NULL CHECK (
        reliability_score >= 0.0 AND reliability_score <= 1.0
    )
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT NOT NULL UNIQUE,
    predicted_priority TEXT CHECK (
        predicted_priority IS NULL
        OR predicted_priority IN ('Critical', 'High', 'Medium', 'Low')
    ),
    confidence_score REAL CHECK (
        confidence_score IS NULL
        OR (confidence_score >= 0.0 AND confidence_score <= 1.0)
    ),
    decision_status TEXT NOT NULL DEFAULT 'PENDING' CHECK (
        decision_status IN ('PENDING', 'DECIDED', 'NEEDS_REVIEW', 'OVERRIDDEN')
    ),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evidence_items (
    evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL,
    evidence_text TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    FOREIGN KEY (decision_id) REFERENCES decisions(decision_id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(source_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS conflicts (
    conflict_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL,
    evidence_id_1 INTEGER NOT NULL,
    evidence_id_2 INTEGER NOT NULL,
    conflict_description TEXT NOT NULL,
    CHECK (evidence_id_1 != evidence_id_2),
    FOREIGN KEY (decision_id) REFERENCES decisions(decision_id) ON DELETE CASCADE,
    FOREIGN KEY (evidence_id_1) REFERENCES evidence_items(evidence_id) ON DELETE CASCADE,
    FOREIGN KEY (evidence_id_2) REFERENCES evidence_items(evidence_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS missing_information (
    missing_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL,
    missing_field TEXT NOT NULL,
    importance TEXT NOT NULL CHECK (
        importance IN ('Critical', 'High', 'Medium', 'Low')
    ),
    FOREIGN KEY (decision_id) REFERENCES decisions(decision_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reasoning_steps (
    step_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL,
    step_description TEXT NOT NULL,
    step_order INTEGER NOT NULL CHECK (step_order >= 1),
    UNIQUE (decision_id, step_order),
    FOREIGN KEY (decision_id) REFERENCES decisions(decision_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS outcomes (
    outcome_id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL UNIQUE,
    actual_outcome TEXT NOT NULL,
    prediction_correct INTEGER CHECK (
        prediction_correct IS NULL OR prediction_correct IN (0, 1)
    ),
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (decision_id) REFERENCES decisions(decision_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_decisions_ticket_id ON decisions(ticket_id);
CREATE INDEX IF NOT EXISTS idx_evidence_decision_id ON evidence_items(decision_id);
CREATE INDEX IF NOT EXISTS idx_conflicts_decision_id ON conflicts(decision_id);
CREATE INDEX IF NOT EXISTS idx_missing_decision_id ON missing_information(decision_id);
CREATE INDEX IF NOT EXISTS idx_reasoning_decision_id ON reasoning_steps(decision_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_decision_id ON outcomes(decision_id);
