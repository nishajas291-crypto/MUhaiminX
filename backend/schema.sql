-- MuhaiminX Part 4: Immutable Hash-Chained Database Schema (SQLite)
-- Core required tables: INVOICES, ANOMALY_LOGS, APPROVALS, USERS, RECEIPTS

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS INVOICES (
    id TEXT PRIMARY KEY,
    vendor TEXT NOT NULL,
    amount REAL NOT NULL,
    file_url TEXT,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'PAID_VERIFIED', 'STEP_UP_REVIEW', 'HARD_LOCK', 'APPROVED', 'REJECTED')),
    hash TEXT NOT NULL,
    vendor_id TEXT,
    currency TEXT NOT NULL DEFAULT 'USD',
    extracted_text TEXT,
    submitted_by_agent TEXT DEFAULT 'web-portal',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ANOMALY_LOGS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    entropy TEXT NOT NULL,
    signals TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    wipe_marker TEXT NOT NULL DEFAULT 'NONE' CHECK (wipe_marker IN ('NONE', 'WIPED_0x000000')),
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE,
    FOREIGN KEY (invoice_id) REFERENCES INVOICES(id)
);

CREATE TABLE IF NOT EXISTS APPROVALS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    cfo_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED')),
    signature TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE,
    FOREIGN KEY (invoice_id) REFERENCES INVOICES(id)
);

CREATE TABLE IF NOT EXISTS USERS (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('CFO', 'Finance', 'Compliance', 'Admin')),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL,
    mfa_secret TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS RECEIPTS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    nonce TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    wipe_marker TEXT NOT NULL DEFAULT 'NONE' CHECK (wipe_marker IN ('NONE', 'WIPED_0x000000')),
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE,
    FOREIGN KEY (invoice_id) REFERENCES INVOICES(id)
);

CREATE TABLE IF NOT EXISTS TAMPER_EVENTS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name TEXT NOT NULL,
    reason TEXT NOT NULL,
    wipe_marker TEXT NOT NULL DEFAULT 'WIPED_0x000000' CHECK (wipe_marker IN ('WIPED_0x000000')),
    timestamp TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS NOTIFICATIONS (
    id TEXT PRIMARY KEY,
    invoice_id TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    target_role TEXT NOT NULL DEFAULT 'CFO',
    read_flag INTEGER NOT NULL DEFAULT 0,
    timestamp TEXT NOT NULL
);

-- Bank accounts seen on paid / CFO-approved invoices (append-only history)
CREATE TABLE IF NOT EXISTS VENDOR_ACCOUNTS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_key TEXT NOT NULL,
    account TEXT NOT NULL,
    invoice_id TEXT NOT NULL,
    source TEXT NOT NULL,
    vendor_name TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_vendor_accounts_no_update
BEFORE UPDATE ON VENDOR_ACCOUNTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: VENDOR_ACCOUNTS rows cannot be updated');
END;
CREATE TRIGGER IF NOT EXISTS trg_vendor_accounts_no_delete
BEFORE DELETE ON VENDOR_ACCOUNTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: VENDOR_ACCOUNTS rows cannot be deleted');
END;

-- Every invoice content that was ever HARD_LOCKed (append-only)
CREATE TABLE IF NOT EXISTS HARD_LOCKS (
    invoice_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    PRIMARY KEY (invoice_id, payload_hash)
);
CREATE TRIGGER IF NOT EXISTS trg_hard_locks_no_update
BEFORE UPDATE ON HARD_LOCKS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: HARD_LOCKS rows cannot be updated');
END;
CREATE TRIGGER IF NOT EXISTS trg_hard_locks_no_delete
BEFORE DELETE ON HARD_LOCKS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: HARD_LOCKS rows cannot be deleted');
END;

-- Masked bank-change explanation shown to the CFO (latest analysis only)
CREATE TABLE IF NOT EXISTS BANK_ALERTS (
    invoice_id TEXT PRIMARY KEY,
    note TEXT NOT NULL
);

-- Immutability triggers: block UPDATE and DELETE on log/audit tables
CREATE TRIGGER IF NOT EXISTS trg_anomaly_logs_no_update
BEFORE UPDATE ON ANOMALY_LOGS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: ANOMALY_LOGS rows cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_anomaly_logs_no_delete
BEFORE DELETE ON ANOMALY_LOGS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: ANOMALY_LOGS rows cannot be deleted');
END;

CREATE TRIGGER IF NOT EXISTS trg_approvals_no_update
BEFORE UPDATE ON APPROVALS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: APPROVALS rows cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_approvals_no_delete
BEFORE DELETE ON APPROVALS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: APPROVALS rows cannot be deleted');
END;

CREATE TRIGGER IF NOT EXISTS trg_receipts_no_update
BEFORE UPDATE ON RECEIPTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: RECEIPTS rows cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_receipts_no_delete
BEFORE DELETE ON RECEIPTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: RECEIPTS rows cannot be deleted');
END;

CREATE TRIGGER IF NOT EXISTS trg_tamper_events_no_update
BEFORE UPDATE ON TAMPER_EVENTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: TAMPER_EVENTS rows cannot be updated');
END;

CREATE TRIGGER IF NOT EXISTS trg_tamper_events_no_delete
BEFORE DELETE ON TAMPER_EVENTS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: TAMPER_EVENTS rows cannot be deleted');
END;

CREATE INDEX IF NOT EXISTS idx_invoices_vendor ON INVOICES(vendor_id);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON INVOICES(status);
CREATE INDEX IF NOT EXISTS idx_anomaly_invoice ON ANOMALY_LOGS(invoice_id);
CREATE INDEX IF NOT EXISTS idx_approvals_invoice ON APPROVALS(invoice_id);
CREATE INDEX IF NOT EXISTS idx_receipts_invoice ON RECEIPTS(invoice_id);

-- Who did what, with the role held at that moment (append-only)
CREATE TABLE IF NOT EXISTS USER_ACTIONS (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    invoice_id TEXT,
    outcome TEXT NOT NULL,
    timestamp TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_user_actions_no_update
BEFORE UPDATE ON USER_ACTIONS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: USER_ACTIONS rows cannot be updated');
END;
CREATE TRIGGER IF NOT EXISTS trg_user_actions_no_delete
BEFORE DELETE ON USER_ACTIONS
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABLE_LOG_VIOLATION: USER_ACTIONS rows cannot be deleted');
END;
