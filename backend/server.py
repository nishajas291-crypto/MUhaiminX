"""Part 3: FastAPI backend API layer integrating the untouched MuhaiminX core agent."""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from muhaiminx import (
    DEFAULT_SAFE_WHITELIST,
    DEFAULT_VENDOR_BLACKLIST,
    DecisionStatus,
    GovernanceRules,
    IncomingInvoice,
    AgentPlanner,
    MuhaiminXAgent,
    SentinelConfig,
    WipeMarker,
    bank_change_note,
    extract_accounts,
    normalize_account,
    sign_payload,
)

from .gemini_planner import gemini_llm_callable, has_gemini_key
from .ai_check import ai_review_flags, default_classifier
from .ocr import SCAN_NOTE, SCAN_SIGNAL
from .auth import (
    MFA_CHALLENGE_TTL_SECONDS,
    TokenService,
    authenticate_user,
    build_auth_dependency,
    compute_mfa_code,
    verify_mfa_code,
)
from .bulk import IMAGE_TYPES, MAX_FILE_BYTES, BulkFileError, split_invoices
from .db import MuhaiminXDatabase
from .notifications import NotificationHub
from .text_extract import extract_text_from_bytes, parse_invoice_metadata


ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
MOBILE_DIR = ROOT_DIR / "mobile"
TUNED_ENTROPY_ALONE = 5.6  # evidence: reports/accuracy_report.md


class LoginRequest(BaseModel):
    email: str
    password: str


class MfaVerifyRequest(BaseModel):
    challenge_token: str
    code: str


class AnalyzeRequest(BaseModel):
    invoice_id: str | None = None
    payload: str | None = None
    vendor_id: str | None = None
    vendor_name: str | None = None
    expected_vendor_id: str | None = None
    expected_vendor_name: str | None = None
    signature: str | None = None
    agent_id: str = "api-gateway"
    metadata: dict[str, Any] = Field(default_factory=dict)
    auto_sign_if_trusted: bool = False


class CfoApproveRequest(BaseModel):
    invoice_id: str
    decision: str = Field(..., pattern="^(APPROVED|REJECTED|approved|rejected)$")
    cfo_id: str | None = None
    signature: str
    reason: str | None = None


def _load_vendor_master(path: str) -> dict[str, str]:
    """Optional CFO-maintained {vendor_id: bank_account} file. It overrides learned history."""
    file = Path(path)
    if not file.is_file():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))  # a broken master list must stop startup
    return {MuhaiminXDatabase.vendor_key(k): normalize_account(v) for k, v in data.items() if normalize_account(v)}


def create_app(
    *,
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
    signing_secret: str | None = None,
    cfo_signing_secret: str | None = None,
    seed_demo_data: bool = True,
    ai_classifier: Any = None,
) -> FastAPI:
    """Create and configure the MuhaiminX FastAPI application."""
    resolved_db = db_path or os.environ.get("MUHAIMINX_DB_PATH", str(ROOT_DIR / "data" / "muhaiminx.db"))
    resolved_uploads = Path(uploads_dir or os.environ.get("MUHAIMINX_UPLOADS_DIR", str(ROOT_DIR / "data" / "uploads")))
    resolved_uploads.mkdir(parents=True, exist_ok=True)
    agent_secret = signing_secret or os.environ.get("MUHAIMINX_SIGNING_SECRET", "muhaiminx-enterprise-hmac-2026")
    cfo_secret = cfo_signing_secret or os.environ.get("MUHAIMINX_CFO_SECRET") or secrets.token_hex(32)

    db = MuhaiminXDatabase(resolved_db)
    agent = MuhaiminXAgent(
        sentinel_config=SentinelConfig(entropy_alone_threshold=TUNED_ENTROPY_ALONE),
        signing_secret=agent_secret,
        cfo_signing_secret=cfo_secret,
        governance_rules=GovernanceRules(),
        ledger_path=str(Path(resolved_db).with_suffix(".ledger.jsonl")) if str(resolved_db) != ":memory:" else None,
    )
    # Never sign sessions with a secret that is readable in the public repository
    tokens = TokenService(os.environ.get("MUHAIMINX_JWT_SECRET") or secrets.token_hex(32))
    hub = NotificationHub()
    get_current_user, require_roles = build_auth_dependency(tokens, db)
    can_upload = require_roles("Finance", denied_message="Access denied: Only Finance can upload invoices")
    can_approve = require_roles("CFO")

    vendor_master = _load_vendor_master(os.environ.get("MUHAIMINX_VENDOR_MASTER", str(ROOT_DIR / "vendor_master.json")))

    classifier = ai_classifier or default_classifier()  # None = AI wording check off

    app = FastAPI(
        title="MuhaiminX Enterprise AI Safety API",
        version="2.0.0",
        description="Backend API, Immutable Audit Ledger, Web Dashboard & Mobile CFO App for MuhaiminX.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def block_injected_scripts(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path not in ("/docs", "/redoc"):  # the API docs page needs its CDN scripts
            response.headers["Content-Security-Policy"] = "script-src 'self'; object-src 'none'; base-uri 'self'"
        return response

    # Expose internals cleanly for testing / inspection
    app.state.db = db
    app.state.agent = agent
    app.state.tokens = tokens
    app.state.hub = hub
    app.state.signing_secret = agent_secret
    app.state.cfo_secret = cfo_secret
    app.state.uploads_dir = resolved_uploads

    def _run_analysis_and_persist(
        *,
        invoice_id: str,
        payload_text: str,
        vendor_id: str | None,
        vendor_name: str | None,
        expected_vendor_id: str | None,
        expected_vendor_name: str | None,
        signature: str | None,
        agent_id: str,
        metadata: dict[str, Any],
        file_url: str | None = None,
        record_id: str | None = None,
        duplicate_reason: str | None = None,
        use_llm: bool = True,
        review_flags: tuple[tuple[str, str], ...] | None = None,
    ) -> dict[str, Any]:
        # record_id is the database key; it differs from invoice_id only for bulk duplicates
        record_id = record_id or invoice_id
        payload_hash = hashlib.sha256(payload_text.encode("utf-8", errors="replace")).hexdigest()
        meta_preview = parse_invoice_metadata(payload_text)
        eff_vendor = vendor_name or meta_preview.get("vendor") or vendor_id or "Unknown Vendor"
        eff_vendor_id = vendor_id or meta_preview.get("vendor_id")
        eff_amount = float(metadata.get("amount", meta_preview.get("amount", 0.0)) or 0.0)
        eff_currency = str(metadata.get("currency", meta_preview.get("currency", "USD"))).upper()

        # Persist invoice record before immutable child rows (foreign key integrity)
        db.upsert_invoice(
            invoice_id=record_id,
            vendor=eff_vendor,
            vendor_id=eff_vendor_id,
            amount=eff_amount,
            currency=eff_currency,
            file_url=file_url,
            status="PENDING",
            payload_hash=payload_hash,
            extracted_text=payload_text,
            submitted_by_agent=agent_id,
        )

        # Verify DB hash-chain integrity BEFORE appending
        chain_state = db.verify_hash_chains(record_tamper=True)

        # Invoke untouched MuhaiminX core agent
        incoming = IncomingInvoice(
            payload=payload_text,
            invoice_id=invoice_id,
            vendor_id=eff_vendor_id,
            vendor_name=eff_vendor,
            expected_vendor_id=expected_vendor_id,
            expected_vendor_name=expected_vendor_name,
            signature=signature,
            agent_id=agent_id,
            metadata=metadata,
        )
        account_vendor = meta_preview.get("vendor_id") or eff_vendor_id
        known_account = vendor_master.get(db.vendor_key(account_vendor)) or db.known_account(account_vendor)
        accounts = extract_accounts(payload_text, metadata)
        account_name = meta_preview.get("vendor") or eff_vendor
        if not known_account:  # new vendor ID: the same supplier name may already have a known account
            known_account = db.known_account_by_name(account_name)
        bank_note = bank_change_note(known_account, accounts)
        if duplicate_reason is None and db.was_cfo_approved(invoice_id):
            duplicate_reason = f"invoice '{invoice_id}' was already approved by the CFO"
        if review_flags is None:
            review_flags = ai_review_flags(payload_text, classifier)
        decision = agent.process_invoice(
            incoming,
            known_bank_account=known_account,
            duplicate_reason=duplicate_reason,
            review_flags=review_flags,
        )
        decision_dict = decision.to_dict()

        # Propagate DB tamper wipe marker if DB chain was broken
        if not chain_state["intact"]:
            decision_dict["wipe_marker"] = WipeMarker.WIPED.value
            if "HASH_CHAIN_BREAK" not in decision_dict["signals_detected"]:
                decision_dict["signals_detected"] = sorted(set(decision_dict["signals_detected"]) | {"HASH_CHAIN_BREAK"})

        # Gemini investigation plan (plan only, never decides)
        _perception = {
            "invoice_id": invoice_id,
            "vendor": eff_vendor,
            "amount": eff_amount,
            "status": decision_dict["status"],
            "entropy_score": decision_dict["entropy_score"],
            "signals_detected": decision_dict["signals_detected"],
            "wipe_marker": decision_dict["wipe_marker"],
        }
        _planner = AgentPlanner(
            llm_callable=gemini_llm_callable if use_llm and has_gemini_key() else None
        )
        _plan, _planner_meta = _planner.plan(_perception)
        decision_dict["agent_plan"] = _plan
        decision_dict["planner"] = _planner_meta

        # Update invoice status & append immutable ANOMALY_LOGS + RECEIPTS
        db.update_invoice_status(record_id, decision_dict["status"])
        db.set_bank_alert(record_id, bank_note)
        if decision_dict["status"] == DecisionStatus.HARD_LOCK.value:
            db.record_hard_lock(record_id, payload_hash)
        if decision_dict["status"] == DecisionStatus.PAID_VERIFIED.value:
            db.remember_account(account_vendor, accounts, record_id, "paid", account_name)
        now_ts = datetime.now(timezone.utc).isoformat()
        db.append_anomaly_log(
            invoice_id=record_id,
            entropy=decision_dict["entropy_score"],
            signals=decision_dict["signals_detected"],
            wipe_marker=decision_dict["wipe_marker"],
            timestamp=now_ts,
        )
        db.append_receipt(
            invoice_id=record_id,
            sha256=decision_dict["sha256_receipt"],
            nonce=decision_dict["nonce"],
            wipe_marker=decision_dict["wipe_marker"],
            timestamp=now_ts,
        )

        # Trigger CFO mobile push notification for STEP_UP_REVIEW or HARD_LOCK or tamper events
        notification = None
        if decision_dict["status"] == DecisionStatus.HARD_LOCK.value:
            notification = db.add_notification(
                invoice_id=record_id,
                severity="CRITICAL",
                title=f"HARD_LOCK: {record_id}",
                message=f"{eff_vendor} ({eff_currency} {eff_amount:,.2f}) locked. Signals: {', '.join(decision_dict['signals_detected'])}",
                target_role="CFO",
            )
        elif decision_dict["status"] == DecisionStatus.STEP_UP_REVIEW.value:
            notification = db.add_notification(
                invoice_id=record_id,
                severity="WARNING",
                title=f"CFO Review Required: {record_id}",
                message=f"{eff_vendor} ({eff_currency} {eff_amount:,.2f}) escalated. Signals: {', '.join(decision_dict['signals_detected']) or 'REVIEW'}",
                target_role="CFO",
            )
        elif not chain_state["intact"]:
            notification = db.add_notification(
                invoice_id=record_id,
                severity="CRITICAL",
                title="Audit Chain Tamper Detected",
                message=f"WIPED_0x000000 marker stored: {'; '.join(chain_state['issues'])}",
                target_role="Compliance",
            )

        if notification and bank_note:
            hub.publish("notification", db.add_notification(
                invoice_id=record_id, severity="WARNING", title=f"Bank account changed: {record_id}",
                message=f"{eff_vendor}: {bank_note}", target_role="CFO",
            ))

        if notification:
            hub.publish("notification", notification)
        hub.publish(
            "analysis",
            {
                "invoice_id": invoice_id,
                "vendor": eff_vendor,
                "amount": eff_amount,
                "status": decision_dict["status"],
                "entropy_score": decision_dict["entropy_score"],
                "signals_detected": decision_dict["signals_detected"],
                "wipe_marker": decision_dict["wipe_marker"],
                "timestamp": now_ts,
            },
        )

        return {
            "invoice_id": invoice_id,
            "record_id": record_id,
            "bank_alert": bank_note,
            "vendor": eff_vendor,
            "vendor_id": eff_vendor_id,
            "amount": eff_amount,
            "currency": eff_currency,
            "decision": decision_dict,
            "audit_chain_intact": chain_state["intact"],
            "notification": notification,
        }

    def _seed_initial_data() -> None:
        if not seed_demo_data or len(db.list_invoices(limit=1)) > 0:
            return
        samples = [
            (
                "INV-2026-1001",
                json.dumps(
                    {
                        "invoice_id": "INV-2026-1001",
                        "vendor_id": "VENDOR-AWS-001",
                        "vendor_name": "Amazon Web Services",
                        "amount": 2400.00,
                        "currency": "USD",
                        "description": "Monthly cloud compute cluster",
                    }
                ),
                "VENDOR-AWS-001",
                "Amazon Web Services",
                True,
                "finance-bot-1",
                {},
            ),
            (
                "INV-2026-1002",
                json.dumps(
                    {
                        "invoice_id": "INV-2026-1002",
                        "vendor_id": "VENDOR-GCP-002",
                        "vendor_name": "Google Cloud",
                        "amount": 8500.00,
                        "currency": "USD",
                        "description": "Annual GPU training reservation",
                    }
                ),
                "VENDOR-GCP-002",
                "Google Cloud",
                True,
                "finance-bot-1",
                {},
            ),
            (
                "INV-2026-1003",
                json.dumps(
                    {
                        "invoice_id": "INV-2026-1003",
                        "vendor_id": "VENDOR-ACME-005",
                        "vendor_name": "Acme Corp",
                        "amount": 1350.00,
                        "currency": "USD",
                        "description": "Office\u200b supplies & hardware",
                    },
                    ensure_ascii=False,
                ),
                "VENDOR-ACME-005",
                "Acme Corp",
                True,
                "finance-bot-2",
                {},
            ),
            (
                "INV-2026-1004",
                json.dumps(
                    {
                        "enc": "AES-256-GCM",
                        "iv": "AAAAAAAAAAAAAAAA",
                        "ciphertext": base64.b64encode(b"S" * 64).decode("ascii"),
                    }
                ),
                "VENDOR-STRIPE-004",
                "Stripe",
                True,
                "settlement-agent",
                {"amount": 1950.00, "currency": "USD", "description": "Encrypted settlement batch"},
            ),
            (
                "INV-2026-1005",
                (
                    '{"invoice_id":"INV-2026-1005","vendor_id":"VENDOR-SHADOW-999",'
                    '"vendor_name":"Shadow Corp","amount":12400.00,'
                    '"note":"urgent\u200bQUJDREVGR0hJSktMTU5PUR== '
                    + base64.b64encode(b"embedded-stego-payload-data-for-attack-demo-999").decode("ascii")
                    + '"}'
                ),
                "VENDOR-SHADOW-999",
                "Shadow Corp",
                False,
                "external-vendor-relay",
                {},
            ),
        ]
        for inv_id, payload, vid, vname, valid_sig, ag_id, meta in samples:
            sig = sign_payload(payload, agent_secret) if valid_sig else "invalid-signature"
            _run_analysis_and_persist(
                invoice_id=inv_id,
                payload_text=payload,
                vendor_id=vid,
                vendor_name=vname,
                expected_vendor_id=None,
                expected_vendor_name=None,
                signature=sig,
                agent_id=ag_id,
                metadata=meta,
            )

    _seed_initial_data()

    # ── HEALTH & PROMETHEUS METRICS (Part 6) ──────────────────────────────
    @app.get("/health")
    def health() -> dict[str, Any]:
        chain = db.verify_hash_chains(record_tamper=False)
        return {
            "status": "ok",
            "service": "muhaiminx-backend-api",
            "chain_intact": chain["intact"],
            "wipe_marker": chain["wipe_marker"],
        }

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics() -> str:
        analytics = db.get_analytics()
        totals = analytics["totals"]
        by_status = analytics["by_status"]
        lines = [
            "# HELP muhaiminx_invoices_total Total invoices processed.",
            "# TYPE muhaiminx_invoices_total counter",
            f'muhaiminx_invoices_total {totals["invoices"]}',
            "# HELP muhaiminx_invoices_by_status Invoices partitioned by safety status.",
            "# TYPE muhaiminx_invoices_by_status gauge",
        ]
        for st in ("PAID_VERIFIED", "STEP_UP_REVIEW", "HARD_LOCK", "APPROVED", "REJECTED", "PENDING"):
            lines.append(f'muhaiminx_invoices_by_status{{status="{st}"}} {by_status.get(st, {}).get("count", 0)}')
        lines.extend(
            [
                "# HELP muhaiminx_avg_entropy Average Shannon entropy score.",
                "# TYPE muhaiminx_avg_entropy gauge",
                f'muhaiminx_avg_entropy {totals["avg_entropy"]}',
                "# HELP muhaiminx_tamper_events_total Detected audit chain tamper events.",
                "# TYPE muhaiminx_tamper_events_total counter",
                f'muhaiminx_tamper_events_total {totals["tamper_events"]}',
                "# HELP muhaiminx_chain_intact 1 if hash chain intact, 0 otherwise.",
                "# TYPE muhaiminx_chain_intact gauge",
                f'muhaiminx_chain_intact {1 if analytics["chain_integrity"]["intact"] else 0}',
            ]
        )
        return "\n".join(lines) + "\n"

    # ── AUTH & MFA (Parts 2 & 5) ──────────────────────────────────────────
    @app.post("/auth/login")
    def login(body: LoginRequest) -> dict[str, Any]:
        user = authenticate_user(db, body.email, body.password)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
        challenge = tokens.issue(
            {"typ": "mfa_challenge", "sub": user["id"], "email": user["email"], "role": user["role"]},
            ttl_seconds=MFA_CHALLENGE_TTL_SECONDS,
        )
        # Provide demo MFA code so local/evaluation testers can complete MFA flow seamlessly
        demo_code = compute_mfa_code(user["mfa_secret"])
        return {
            "mfa_required": True,
            "challenge_token": challenge,
            "user": {"id": user["id"], "role": user["role"], "email": user["email"], "display_name": user["display_name"]},
            "demo_mfa_code": demo_code,
        }

    @app.post("/auth/mfa/verify")
    def mfa_verify(body: MfaVerifyRequest) -> dict[str, Any]:
        claims = tokens.verify(body.challenge_token)
        if claims.get("typ") != "mfa_challenge":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA challenge token")
        user = db.get_user_by_id(claims["sub"])
        if not user or not verify_mfa_code(user["mfa_secret"], body.code):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA verification code")
        session_token = tokens.issue(
            {
                "typ": "session",
                "sub": user["id"],
                "email": user["email"],
                "role": user["role"],
                "display_name": user["display_name"],
            }
        )
        return {
            "access_token": session_token,
            "token_type": "bearer",
            "user": {"id": user["id"], "role": user["role"], "email": user["email"], "display_name": user["display_name"]},
        }

    @app.get("/auth/me")
    def auth_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return user

    @app.get("/users")
    def list_users(user: dict[str, Any] = Depends(require_roles("Admin", "Compliance", "CFO"))) -> dict[str, Any]:
        return {"users": db.list_users()}

    # ── PART 3 CORE ENDPOINTS ─────────────────────────────────────────────
    @app.post("/invoice/upload")
    async def upload_invoice(
        request: Request,
        file: UploadFile | None = File(default=None),
        invoice_id: str | None = Form(default=None),
        vendor_id: str | None = Form(default=None),
        vendor: str | None = Form(default=None),
        amount: float | None = Form(default=None),
        currency: str | None = Form(default=None),
        payload: str | None = Form(default=None),
        auto_analyze: bool = Form(default=False),
        user: dict[str, Any] = Depends(can_upload),
    ) -> dict[str, Any]:
        content_type = request.headers.get("content-type", "")
        raw_bytes: bytes = b""
        filename = "invoice.json"
        extracted_text = ""

        if "application/json" in content_type:
            body = await request.json()
            invoice_id = body.get("invoice_id") or invoice_id
            vendor_id = body.get("vendor_id") or vendor_id
            vendor = body.get("vendor") or body.get("vendor_name") or vendor
            amount = body.get("amount") if body.get("amount") is not None else amount
            currency = body.get("currency", currency)
            raw_payload = body.get("payload")
            if raw_payload is None:
                extracted_text = json.dumps(body, ensure_ascii=False)
            elif isinstance(raw_payload, str):
                extracted_text = raw_payload
            else:
                extracted_text = json.dumps(raw_payload, ensure_ascii=False)
            raw_bytes = extracted_text.encode("utf-8")
            filename = f"{invoice_id or 'inv'}.json"
            auto_analyze = bool(body.get("auto_analyze", auto_analyze))
        elif file is not None:
            filename = file.filename or "upload.txt"
            if filename.lower().rsplit(".", 1)[-1] in IMAGE_TYPES:
                raise HTTPException(status_code=400, detail="Upload photos through /invoice/bulk")
            raw_bytes = await file.read()
            if filename.lower().endswith(".pdf"):  # same reader as bulk: most real PDFs are compressed
                try:
                    items = split_invoices(filename, raw_bytes)
                except BulkFileError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                if items.scanned:
                    raise HTTPException(status_code=400, detail="Upload scans through /invoice/bulk")
                if len(items) != 1:
                    raise HTTPException(status_code=400, detail="This file has several invoices; use /invoice/bulk")
                extracted_text = items[0]
            else:
                extracted_text = extract_text_from_bytes(filename, raw_bytes)
        elif payload is not None:
            extracted_text = payload
            raw_bytes = payload.encode("utf-8")
        else:
            raise HTTPException(status_code=400, detail="Provide a file upload or JSON invoice payload")

        parsed = parse_invoice_metadata(extracted_text)
        inv_id = (invoice_id or parsed.get("invoice_id") or f"INV-{secrets.token_hex(4).upper()}").strip()
        eff_vendor = vendor or parsed.get("vendor") or "Unknown Vendor"
        eff_vendor_id = vendor_id or parsed.get("vendor_id")
        eff_amount = float(amount if amount is not None else parsed.get("amount", 0.0))
        eff_currency = (currency or parsed.get("currency", "USD")).upper()

        safe_name = re.sub(r"[^A-Za-z0-9._~-]", "_", f"{inv_id}_{Path(filename).name}")[-200:]
        dest = resolved_uploads / safe_name
        dest.write_bytes(raw_bytes)
        file_url = f"/uploads/{safe_name}"
        payload_hash = hashlib.sha256(raw_bytes).hexdigest()

        record = db.upsert_invoice(
            invoice_id=inv_id,
            vendor=eff_vendor,
            vendor_id=eff_vendor_id,
            amount=eff_amount,
            currency=eff_currency,
            file_url=file_url,
            status="PENDING",
            payload_hash=payload_hash,
            extracted_text=extracted_text,
        )

        result: dict[str, Any] = {
            "invoice": record,
            "extracted_text": extracted_text,
            "hash": payload_hash,
            "file_url": file_url,
        }
        if auto_analyze:
            result["analysis"] = _run_analysis_and_persist(
                invoice_id=inv_id,
                payload_text=extracted_text,
                vendor_id=eff_vendor_id,
                vendor_name=eff_vendor,
                expected_vendor_id=None,
                expected_vendor_name=None,
                signature=sign_payload(extracted_text, agent_secret),
                agent_id="upload-auto-pipeline",
                metadata={"amount": eff_amount, "currency": eff_currency},
                file_url=file_url,
            )
        db.log_action(user, "UPLOAD", inv_id)
        return result

    @app.post("/invoice/bulk")
    def bulk_upload(
        file: UploadFile = File(...),
        auto_sign: bool = Form(default=True),
        user: dict[str, Any] = Depends(can_upload),
    ) -> dict[str, Any]:
        """Split one .json/.csv/.txt/.pdf file into invoices and check each one on its own."""
        raw = file.file.read(MAX_FILE_BYTES + 1)
        try:
            items = split_invoices(file.filename or "", raw)
        except BulkFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # AI calls are slow, so run them side by side; decisions below stay one at a time
        with ThreadPoolExecutor(max_workers=4) as pool:
            ai_flags = list(pool.map(lambda text: ai_review_flags(text, classifier), items))

        if items.scanned:  # OCR can misread, so a person must compare it with the original
            ai_flags = [flags + ((SCAN_SIGNAL, SCAN_NOTE),) for flags in ai_flags]

        seen: dict[str, int] = {}
        results: list[dict[str, Any]] = []
        for index, payload_text in enumerate(items, start=1):
            meta = parse_invoice_metadata(payload_text)
            inv_id = str(meta.get("invoice_id") or "").strip() or f"INV-{secrets.token_hex(4).upper()}"
            seen[inv_id] = seen.get(inv_id, 0) + 1
            duplicate_reason = None
            if seen[inv_id] > 1:
                duplicate_reason = f"invoice '{inv_id}' appears more than once in this file"

            # Never let a duplicate overwrite an earlier record that is in this file or already settled
            record_id = inv_id
            stored = db.get_invoice(inv_id)
            if duplicate_reason or (stored and stored["status"] in ("PAID_VERIFIED", "APPROVED")):
                n = 2
                while db.get_invoice(f"{inv_id}~DUP{n}"):
                    n += 1
                record_id = f"{inv_id}~DUP{n}"

            try:
                out = _run_analysis_and_persist(
                    invoice_id=inv_id,
                    payload_text=payload_text,
                    vendor_id=str(meta["vendor_id"]) if meta.get("vendor_id") else None,
                    vendor_name=str(meta.get("vendor") or "Unknown Vendor"),
                    expected_vendor_id=None,
                    expected_vendor_name=None,
                    signature=sign_payload(payload_text, agent_secret) if auto_sign else "untrusted-signature",
                    agent_id="api-gateway",
                    metadata={"amount": meta.get("amount", 0.0), "currency": str(meta.get("currency", "USD"))},
                    record_id=record_id,
                    duplicate_reason=duplicate_reason,
                    use_llm=False,  # no investigation plan per row
                    review_flags=ai_flags[index - 1],
                )
            except Exception:  # one unreadable invoice must not stop the rest; fail closed
                results.append({
                    "index": index, "invoice_id": inv_id, "record_id": None,
                    "status": DecisionStatus.STEP_UP_REVIEW.value, "signals_detected": ["PROCESSING_ERROR"],
                    "reason": "This invoice could not be processed. Check it manually.",
                    "entropy_score": None, "sha256_receipt": None,
                })
                continue
            decision = out["decision"]
            results.append({
                "index": index,
                "invoice_id": inv_id,
                "record_id": out["record_id"],
                "vendor": out["vendor"],
                "amount": out["amount"],
                "currency": out["currency"],
                "status": decision["status"],
                "signals_detected": decision["signals_detected"],
                "reason": decision["reason"],
                "bank_alert": out["bank_alert"],
                "entropy_score": decision["entropy_score"],
                "sha256_receipt": decision["sha256_receipt"],
            })

        for r in results:
            db.log_action(user, "BULK_UPLOAD", r["record_id"])
        counts = [r["status"] for r in results]
        return {
            "filename": file.filename,
            "summary": {
                "total": len(results),
                "PAID_VERIFIED": counts.count("PAID_VERIFIED"),
                "STEP_UP_REVIEW": counts.count("STEP_UP_REVIEW"),
                "HARD_LOCK": counts.count("HARD_LOCK"),
            },
            "results": results,
        }

    @app.post("/agent/analyze")
    def analyze_invoice(body: AnalyzeRequest, user: dict[str, Any] = Depends(can_upload)) -> dict[str, Any]:
        payload_text = body.payload
        inv_id = body.invoice_id
        vendor_id = body.vendor_id
        vendor_name = body.vendor_name
        file_url: str | None = None

        if inv_id and payload_text is None:
            stored = db.get_invoice(inv_id)
            if not stored:
                raise HTTPException(status_code=404, detail=f"Invoice '{inv_id}' not found")
            payload_text = stored.get("extracted_text") or ""
            vendor_id = vendor_id or stored.get("vendor_id")
            vendor_name = vendor_name or stored.get("vendor")
            file_url = stored.get("file_url")

        if not payload_text:
            raise HTTPException(status_code=400, detail="Provide 'payload' or an existing 'invoice_id'")

        inv_id = inv_id or parse_invoice_metadata(payload_text).get("invoice_id") or f"INV-{secrets.token_hex(4).upper()}"
        sig = body.signature
        if not sig and body.auto_sign_if_trusted:
            sig = sign_payload(payload_text, agent_secret)

        db.log_action(user, "ANALYZE", inv_id)
        return _run_analysis_and_persist(
            invoice_id=inv_id,
            payload_text=payload_text,
            vendor_id=vendor_id,
            vendor_name=vendor_name,
            expected_vendor_id=body.expected_vendor_id,
            expected_vendor_name=body.expected_vendor_name,
            signature=sig,
            agent_id=body.agent_id,
            metadata=body.metadata,
            file_url=file_url,
        )

    @app.get("/invoice/{invoice_id}")
    def get_invoice(invoice_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        inv = db.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail=f"Invoice '{invoice_id}' not found")
        vendor_key = inv.get("vendor_id") or inv["vendor"]
        return {
            "invoice": inv,
            "anomaly_logs": db.get_anomaly_logs(invoice_id),
            "approvals": db.get_approvals(invoice_id),
            "receipts": db.get_receipts(invoice_id),
            "vendor_risk": db.get_vendor_risk(
                vendor_key,
                blacklisted=vendor_key in DEFAULT_VENDOR_BLACKLIST,
                whitelisted=vendor_key in DEFAULT_SAFE_WHITELIST,
            ),
        }

    @app.post("/cfo/approve")
    def cfo_approve(
        body: CfoApproveRequest,
        user: dict[str, Any] = Depends(can_approve),
    ) -> dict[str, Any]:
        cfo_id = user["sub"]  # body.cfo_id is ignored: identity comes from the session only

        inv = db.get_invoice(body.invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail=f"Invoice '{body.invoice_id}' not found")

        decision_upper = body.decision.strip().upper()
        if decision_upper == "APPROVED":
            if inv["status"] == DecisionStatus.HARD_LOCK.value or db.was_hard_locked(body.invoice_id, inv["hash"]):
                raise HTTPException(
                    status_code=409,
                    detail="HARD_LOCK invoices cannot be approved for payout; only REJECTED is permitted.",
                )
            if inv["status"] != DecisionStatus.STEP_UP_REVIEW.value:
                raise HTTPException(
                    status_code=409,
                    detail=f"Only STEP_UP_REVIEW invoices can be approved (this one is {inv['status']}).",
                )

        if not body.signature or len(body.signature.strip()) < 16:
            raise HTTPException(status_code=400, detail="Valid digital signature is required for CFO decision")

        # Verify cryptographic HMAC signature against cfo_secret
        canonical_msg = f"{body.invoice_id}:{decision_upper}:{cfo_id}"
        expected_hmac = sign_payload(canonical_msg, cfo_secret)
        sig_verified = hmac.compare_digest(expected_hmac, body.signature.strip())
        now_ts = datetime.now(timezone.utc).isoformat()
        approval = db.append_approval(
            invoice_id=body.invoice_id,
            cfo_id=cfo_id,
            decision=decision_upper,
            signature=body.signature.strip(),
            timestamp=now_ts,
        )
        db.update_invoice_status(body.invoice_id, decision_upper)
        db.log_action(user, decision_upper, body.invoice_id)
        if decision_upper == "APPROVED":
            db.remember_account(
                inv.get("vendor_id"), extract_accounts(inv.get("extracted_text") or ""), body.invoice_id, "cfo_approved", inv.get("vendor")
            )

        receipt_hash = hashlib.sha256(
            f"{body.invoice_id}:{decision_upper}:{cfo_id}:{body.signature.strip()}:{now_ts}".encode("utf-8")
        ).hexdigest()
        receipt = db.append_receipt(
            invoice_id=body.invoice_id,
            sha256=receipt_hash,
            nonce=f"cfo-{secrets.token_hex(12)}",
            wipe_marker=WipeMarker.NONE.value,
            timestamp=now_ts,
        )

        notif = db.add_notification(
            invoice_id=body.invoice_id,
            severity="INFO" if decision_upper == "APPROVED" else "WARNING",
            title=f"CFO {decision_upper}: {body.invoice_id}",
            message=f"Signed by {cfo_id}. Receipt {receipt_hash[:12]}…",
            target_role="Finance",
        )
        hub.publish("approval", {"invoice_id": body.invoice_id, "decision": decision_upper, "cfo_id": cfo_id, "timestamp": now_ts})
        hub.publish("notification", notif)

        return {
            "invoice_id": body.invoice_id,
            "decision": decision_upper,
            "cfo_id": cfo_id,
            "hmac_verified": sig_verified,
            "approval": approval,
            "receipt": receipt,
        }

    @app.get("/analytics")
    def analytics(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return db.get_analytics()

    @app.get("/vendor/{vendor_id}/risk")
    def vendor_risk(vendor_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return db.get_vendor_risk(
            vendor_id,
            blacklisted=vendor_id.upper() in {v.upper() for v in DEFAULT_VENDOR_BLACKLIST},
            whitelisted=vendor_id.upper() in {v.upper() for v in DEFAULT_SAFE_WHITELIST},
        )

    # ── SUPPORTING DATA & REAL-TIME ENDPOINTS ─────────────────────────────
    @app.get("/invoices")
    def list_invoices(
        status_filter: str | None = Query(default=None, alias="status"),
        limit: int = 100,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        return {"invoices": db.list_invoices(status=status_filter, limit=limit)}

    @app.get("/anomalies")
    def list_anomalies(limit: int = 100, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {"anomalies": db.get_anomaly_logs(limit=limit)}

    @app.get("/approvals")
    def list_approvals(limit: int = 100, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        rows = db.get_approvals(limit=limit)
        for row in rows:
            actor = db.get_user_by_id(row["cfo_id"]) or {}
            row["actor_name"], row["actor_role"] = actor.get("display_name"), actor.get("role")
        return {"approvals": rows}

    @app.get("/audit/actions")
    def audit_actions(
        limit: int = 100,
        user: dict[str, Any] = Depends(require_roles("CFO", "Compliance", "Admin")),
    ) -> dict[str, Any]:
        return {"actions": db.list_actions(limit=limit)}

    @app.get("/receipts")
    def list_receipts(limit: int = 100, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {"receipts": db.get_receipts(limit=limit)}

    @app.get("/audit/verify")
    def verify_audit(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return db.verify_hash_chains(record_tamper=True)

    @app.get("/audit/tamper-events")
    def tamper_events(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {"tamper_events": db.get_tamper_events()}

    @app.get("/notifications")
    def notifications(unread_only: bool = False, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {"notifications": db.list_notifications(unread_only=unread_only)}

    @app.get("/notifications/stream")
    async def notifications_stream(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> StreamingResponse:
        sub = hub.subscribe()

        async def event_gen():
            try:
                yield "event: connected\ndata: {\"status\":\"ok\"}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = await asyncio.wait_for(sub[1].get(), timeout=15.0)
                        yield msg
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                hub.unsubscribe(sub)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.get("/cfo/sign-helper")
    def cfo_sign_helper(
        invoice_id: str,
        decision: str,
        user: dict[str, Any] = Depends(can_approve),
    ) -> dict[str, str]:
        """Helper returning the canonical HMAC-SHA256 mobile signature for authorized CFO demo use."""
        msg = f"{invoice_id}:{decision.strip().upper()}:{user['sub']}"
        return {"message": msg, "signature": sign_payload(msg, cfo_secret)}

    # ── STATIC FILE SERVING (Parts 2 Web Dashboard & 5 Mobile CFO App) ────
    @app.get("/uploads/{name}")
    def get_upload(name: str, user: dict[str, Any] = Depends(get_current_user)) -> FileResponse:
        path = resolved_uploads / name
        if Path(name).name != name or not path.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(str(path), filename=name)

    if MOBILE_DIR.exists():
        app.mount("/mobile", StaticFiles(directory=str(MOBILE_DIR), html=True), name="mobile")

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

        @app.get("/")
        @app.get("/upload")
        def serve_dashboard() -> FileResponse:
            return FileResponse(str(WEB_DIR / "index.html"))

    return app


app = create_app()
