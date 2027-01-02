(() => {
  const state = {
    view: "analytics",
    token: localStorage.getItem("mx_token") || null,
    user: null, // always loaded from /auth/me, never from browser storage
    challengeToken: null,
    anomalies: [],
    invoices: [],
  };

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fmtMoney = (n, cur) => `${!cur || cur === "USD" ? "$" : esc(cur) + " "}${Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const shortHash = (h) => (h ? `${h.slice(0, 10)}…${h.slice(-6)}` : "—");
  const fmtTime = (t) => (t ? new Date(t).toLocaleString() : "—");

  // ── Theme toggle ────────────────────────────────────────────────────────
  const savedTheme = localStorage.getItem("mx_theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  $("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("mx_theme", next);
  });

  // ── Toast notifications ─────────────────────────────────────────────────
  function showToast(title, msg, severity = "INFO") {
    const el = document.createElement("div");
    el.className = `toast ${severity}`;
    el.innerHTML = `<strong>${esc(title)}</strong><div class="muted">${esc(msg)}</div>`;
    $("toast-container").appendChild(el);
    setTimeout(() => el.remove(), 5000);
  }

  // ── Navigation ──────────────────────────────────────────────────────────
  const viewTitles = {
    analytics: "Analytics Dashboard",
    upload: "Invoice Upload & Analysis",
    anomalies: "Real-Time Anomaly Viewer",
    approvals: "CFO Approval Workflow",
    vendors: "Vendor Risk Profile",
    roles: "User Roles & Audit Receipts",
  };
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.view;
      state.view = target;
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${target}`));
      $("page-title").textContent = viewTitles[target] || target;
      $("sidebar").classList.remove("open");
    });
  });
  $("mobile-menu-btn").addEventListener("click", () => $("sidebar").classList.toggle("open"));

  // ── Session (role comes only from the server) ───────────────────────────
  const canApprove = () => state.user?.role === "CFO";
  const canUpload = () => state.user?.role === "Finance";
  const UPLOAD_DENIED = "Access denied: Only Finance can upload invoices";
  function updateRoleUI() {
    const u = state.user;
    $("role-permission-banner").textContent = u
      ? `Signed in as ${u.display_name}. ${canApprove() ? "Payout approvals enabled." : "Only CFO can sign and approve."}`
      : "Not signed in. Only CFO can sign and approve.";
    $("session-user").textContent = u ? u.display_name : "Not signed in";
    $("login-modal-btn").textContent = u ? "Sign Out" : "Sign In (MFA)";
    const allowed = canUpload();
    document.querySelector('.nav-item[data-view="upload"]').hidden = !allowed;
    $("upload-workspace").hidden = !allowed;
    $("upload-denied").hidden = allowed;
  }

  function signOut() {
    ["mx_token", "mx_user", "mx_role"].forEach((k) => localStorage.removeItem(k));
    location.reload(); // drops every record already on screen
  }

  async function loadSession() {
    localStorage.removeItem("mx_user");
    localStorage.removeItem("mx_role");
    if (!state.token) return;
    const res = await authGet("/auth/me");
    if (!res.ok) return signOut();
    state.user = await res.json();
  }

  // ── Login + MFA Modal ───────────────────────────────────────────────────
  $("login-modal-btn").addEventListener("click", () => (state.user ? signOut() : $("login-modal").classList.remove("hidden")));
  $("close-login-modal").addEventListener("click", () => $("login-modal").classList.add("hidden"));
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("login-email").value, password: $("login-password").value }),
    });
    const data = await res.json();
    if (!res.ok) return showToast("Login Failed", data.detail || "Invalid credentials", "CRITICAL");
    state.challengeToken = data.challenge_token;
    $("mfa-hint").textContent = `Demo OTP: ${data.demo_mfa_code}`;
    $("mfa-code").value = data.demo_mfa_code;
    $("login-form").classList.add("hidden");
    $("mfa-form").classList.remove("hidden");
  });
  $("mfa-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/auth/mfa/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ challenge_token: state.challengeToken, code: $("mfa-code").value }),
    });
    const data = await res.json();
    if (!res.ok) return showToast("MFA Failed", data.detail || "Invalid code", "CRITICAL");
    state.token = data.access_token;
    localStorage.setItem("mx_token", state.token);
    await loadSession();
    $("login-modal").classList.add("hidden");
    $("login-form").classList.remove("hidden");
    $("mfa-form").classList.add("hidden");
    updateRoleUI();
    await loadAll();
    connectSSE();
    showToast("Authenticated", `Welcome, ${state.user.display_name}`, "INFO");
  });

  // ── SVG Charts ──────────────────────────────────────────────────────────
  function renderEntropyChart(timeline) {
    const box = $("entropy-chart");
    if (!timeline.length) {
      box.innerHTML = `<div class="muted">No entropy samples yet.</div>`;
      return;
    }
    const w = 520, h = 190, pad = 28;
    const maxY = 8.0;
    const xStep = timeline.length > 1 ? (w - pad * 2) / (timeline.length - 1) : 0;
    const pts = timeline.map((p, i) => {
      const x = pad + i * xStep;
      const y = h - pad - (Math.min(p.entropy, maxY) / maxY) * (h - pad * 2);
      return { x, y, ...p };
    });
    const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const thY = h - pad - (4.9 / maxY) * (h - pad * 2);
    const safeY = h - pad - (4.9 / maxY) * (h - pad * 2);
    box.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="190">
        <line x1="${pad}" y1="${thY}" x2="${w - pad}" y2="${thY}" stroke="#f59e0b" stroke-dasharray="4 4" stroke-width="1"/>
        <text x="${w - pad - 2}" y="${thY - 4}" fill="#f59e0b" font-size="9" text-anchor="end">4.9 (5.6 alone)</text>
        <line x1="${pad}" y1="${safeY}" x2="${w - pad}" y2="${safeY}" stroke="#22c55e" stroke-dasharray="4 4" stroke-width="1"/>
        <text x="${w - pad - 2}" y="${safeY - 4}" fill="#22c55e" font-size="9" text-anchor="end">5.6 safe vendor</text>
        <path d="${pathD}" fill="none" stroke="#38bdf8" stroke-width="2.5"/>
        ${pts.map((p) => `<circle cx="${p.x}" cy="${p.y}" r="${p.signal_count >= 2 ? 5 : 3.5}" fill="${p.signal_count >= 2 ? "#ef4444" : p.signal_count === 1 ? "#f59e0b" : "#22c55e"}"><title>${p.entropy} bits/byte (${p.signal_count} signals)</title></circle>`).join("")}
      </svg>`;
  }

  function renderBarChart(targetId, entries, colorFn) {
    const box = $(targetId);
    if (!entries.length) {
      box.innerHTML = `<div class="muted">No data recorded yet.</div>`;
      return;
    }
    const max = Math.max(...entries.map((e) => e.value), 1);
    box.innerHTML = entries
      .map(
        (e) => `
      <div style="margin-bottom:9px">
        <div style="display:flex;justify-content:space-between;font-size:0.78rem;margin-bottom:3px">
          <span>${esc(e.label)}</span><strong>${e.value}</strong>
        </div>
        <div style="background:var(--surface-2);border-radius:6px;height:10px;overflow:hidden">
          <div style="width:${(e.value / max) * 100}%;height:100%;background:${colorFn(e.label)}"></div>
        </div>
      </div>`
      )
      .join("");
  }

  const authHeaders = () => (state.token ? { Authorization: `Bearer ${state.token}` } : {});
  const authGet = (url) => fetch(url, { headers: authHeaders() });

  // ── Data Loaders ────────────────────────────────────────────────────────
  async function loadAll() {
    if (!state.user) return;
    const [anRes, invRes, anoRes, appRes, recRes] = await Promise.all([
      authGet("/analytics").then((r) => r.json()),
      authGet("/invoices").then((r) => r.json()),
      authGet("/anomalies").then((r) => r.json()),
      authGet("/approvals").then((r) => r.json()),
      authGet("/receipts").then((r) => r.json()),
    ]);
    state.invoices = invRes.invoices || [];
    state.anomalies = anoRes.anomalies || [];

    const t = anRes.totals;
    const intact = anRes.chain_integrity.intact;
    $("sidebar-chain-dot").className = `dot ${intact ? "dot-ok" : "dot-danger"}`;
    $("sidebar-chain-text").textContent = intact ? "Hash Chain Intact" : "TAMPER: WIPED_0x000000";

    $("kpi-grid").innerHTML = [
      { label: "Total Invoices", value: t.invoices, sub: fmtMoney(t.volume_usd) },
      { label: "Paid Verified", value: anRes.by_status.PAID_VERIFIED?.count || 0, sub: "Zero unauthorized payouts" },
      { label: "CFO Step-Up Review", value: anRes.by_status.STEP_UP_REVIEW?.count || 0, sub: `${t.fp_soft_review_rate_pct}% soft-reviewed` },
      { label: "Hard Locked", value: anRes.by_status.HARD_LOCK?.count || 0, sub: "Memory wiped on lock" },
      { label: "Avg Entropy", value: t.avg_entropy.toFixed(2), sub: "Shannon bits / byte" },
      { label: "Tamper Events", value: t.tamper_events, sub: intact ? "WIPED marker: NONE" : "WIPED_0x000000" },
    ]
      .map((k) => `<div class="kpi-card"><div class="kpi-label">${k.label}</div><div class="kpi-value">${k.value}</div><div class="kpi-sub">${k.sub}</div></div>`)
      .join("");

    renderEntropyChart(anRes.entropy_timeline || []);
    const statusColors = { PAID_VERIFIED: "#22c55e", APPROVED: "#10b981", STEP_UP_REVIEW: "#f59e0b", PENDING: "#94a3b8", HARD_LOCK: "#ef4444", REJECTED: "#f43f5e" };
    renderBarChart(
      "status-chart",
      Object.entries(anRes.by_status || {}).map(([label, v]) => ({ label, value: v.count })),
      (label) => statusColors[label] || "#38bdf8"
    );
    renderBarChart(
      "signals-chart",
      Object.entries(anRes.signal_counts || {}).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value })),
      () => "#6366f1"
    );

    $("recent-invoices-tbody").innerHTML = state.invoices
      .slice(0, 8)
      .map(
        (inv) => `<tr data-inv="${esc(inv.id)}">
          <td><strong>${esc(inv.id)}</strong></td><td>${esc(inv.vendor)}</td><td>${fmtMoney(inv.amount, inv.currency)}</td>
          <td><span class="status-badge status-${inv.status}">${inv.status}</span></td>
        </tr>`
      )
      .join("");
    $("recent-invoices-tbody").querySelectorAll("tr").forEach((tr) =>
      tr.addEventListener("click", () => inspectInvoice(tr.dataset.inv))
    );

    renderAnomalies();
    renderApprovals(appRes.approvals || []);
    renderVendors(anRes.top_vendors || []);
    renderReceipts(recRes.receipts || []);
    if (state.user.role !== "Finance") {
      const log = await authGet("/audit/actions").then((r) => r.json());
      $("actions-tbody").innerHTML = (log.actions || [])
        .map((a) => `<tr><td>${esc(a.display_name)}</td><td>${esc(a.role)}</td><td>${esc(a.action)}</td><td>${esc(a.invoice_id || "—")}</td><td>${esc(a.outcome)}</td><td>${fmtTime(a.timestamp)}</td></tr>`)
        .join("");
    }
  }

  function renderAnomalies() {
    const q = ($("anomaly-filter").value || "").toLowerCase();
    const rows = state.anomalies.filter(
      (a) => a.invoice_id.toLowerCase().includes(q) || a.signals.join(" ").toLowerCase().includes(q)
    );
    $("anomalies-tbody").innerHTML = rows
      .map((a) => {
        const pct = Math.min(100, (parseFloat(a.entropy) / 8) * 100);
        const sigs = a.signals.length ? a.signals.map((s) => `<span class="signal-chip">${esc(s)}</span>`).join("") : `<span class="muted">clean</span>`;
        return `<tr data-inv="${esc(a.invoice_id)}">
          <td>#${a.seq}</td><td><strong>${esc(a.invoice_id)}</strong></td>
          <td>${esc(a.entropy)}<span class="entropy-bar"><span class="entropy-fill" style="width:${pct}%"></span></span></td>
          <td>${sigs}</td>
          <td><span class="status-badge ${a.wipe_marker === "NONE" ? "status-PAID_VERIFIED" : "status-HARD_LOCK"}">${a.wipe_marker}</span></td>
          <td><code>${shortHash(a.entry_hash)}</code></td>
          <td>${fmtTime(a.timestamp)}</td>
        </tr>`;
      })
      .join("");
    $("anomalies-tbody").querySelectorAll("tr").forEach((tr) =>
      tr.addEventListener("click", () => inspectInvoice(tr.dataset.inv))
    );
  }
  $("anomaly-filter").addEventListener("input", renderAnomalies);

  async function inspectInvoice(invoiceId) {
    const data = await authGet(`/invoice/${encodeURIComponent(invoiceId)}`).then((r) => r.json());
    $("inspector-subtitle").textContent = `Showing full immutable trail for ${invoiceId}`;
    $("invoice-inspector-json").textContent = JSON.stringify(data, null, 2);
    document.querySelector('[data-view="anomalies"]').click();
  }

  function renderApprovals(approvalsList) {
    const pending = state.invoices.filter((i) => i.status === "STEP_UP_REVIEW" || i.status === "HARD_LOCK");
    $("pending-count-badge").textContent = pending.length;
    $("pending-approvals-list").innerHTML = pending.length
      ? pending
          .map(
            (inv) => `
          <div class="approval-card">
            <div class="approval-top">
              <strong>${esc(inv.id)} — ${esc(inv.vendor)}</strong>
              <span class="status-badge status-${inv.status}">${inv.status}</span>
            </div>
            <div class="muted">Amount: <strong>${fmtMoney(inv.amount, inv.currency)}</strong> · Vendor ID: ${esc(inv.vendor_id || "—")}</div>
            ${inv.bank_alert ? `<div><strong>⚠ ${esc(inv.bank_alert)}</strong></div>` : ""}
            <div class="approval-actions">
              ${
                canApprove()
                  ? `${inv.status !== "HARD_LOCK" ? `<button class="btn-ok btn-sm" data-act="APPROVED" data-id="${esc(inv.id)}">✓ Sign &amp; Approve</button>` : `<span class="muted">Locked — Reject only</span>`}
                     <button class="btn-danger btn-sm" data-act="REJECTED" data-id="${esc(inv.id)}">✕ Reject</button>`
                  : `<span class="muted">Only CFO can sign and approve</span>`
              }
              <button class="btn-ghost btn-sm" data-inspect="${esc(inv.id)}">Inspect Trail</button>
            </div>
          </div>`
          )
          .join("")
      : `<div class="muted">No pending approvals. All payouts verified!</div>`;

    $("pending-approvals-list").querySelectorAll("[data-act]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const invId = btn.dataset.id;
        const decision = btn.dataset.act;
        const helperRes = await fetch(`/cfo/sign-helper?invoice_id=${encodeURIComponent(invId)}&decision=${decision}`, {
          headers: authHeaders(),
        });
        if (!helperRes.ok) return showToast("Not Allowed", "Only CFO can sign and approve", "CRITICAL");
        const helper = await helperRes.json();
        const headers = { "Content-Type": "application/json", ...authHeaders() };
        const res = await fetch("/cfo/approve", {
          method: "POST",
          headers,
          body: JSON.stringify({ invoice_id: invId, decision, signature: helper.signature }),
        });
        const data = await res.json();
        if (!res.ok) return showToast("Approval Blocked", data.detail || "Denied", "CRITICAL");
        showToast(`Invoice ${decision}`, `${invId} digitally signed & recorded.`, decision === "APPROVED" ? "INFO" : "WARNING");
        loadAll();
      })
    );
    $("pending-approvals-list").querySelectorAll("[data-inspect]").forEach((btn) =>
      btn.addEventListener("click", () => inspectInvoice(btn.dataset.inspect))
    );

    if (approvalsList) {
      $("approvals-tbody").innerHTML = approvalsList
        .map(
          (a) => `<tr><td>#${a.seq}</td><td>${esc(a.invoice_id)}</td><td>${esc(a.actor_name || a.cfo_id)}</td>
            <td><span class="status-badge status-${a.decision}">${a.decision}</span></td>
            <td><code>${shortHash(a.signature)}</code></td><td>${fmtTime(a.timestamp)}</td></tr>`
        )
        .join("");
    }
  }

  function renderVendors(vendors) {
    $("vendors-tbody").innerHTML = vendors
      .map(
        (v) => `<tr data-vid="${esc(v.vid)}"><td><strong>${esc(v.vid)}</strong></td><td>${esc(v.vname)}</td>
          <td>${v.cnt}</td><td>${fmtMoney(v.total)}</td><td>${v.reviews}</td>
          <td>${v.hard_locks > 0 ? `<span class="status-badge status-HARD_LOCK">${v.hard_locks}</span>` : "0"}</td></tr>`
      )
      .join("");
    $("vendors-tbody").querySelectorAll("tr").forEach((tr) =>
      tr.addEventListener("click", () => loadVendorRisk(tr.dataset.vid))
    );
    if (vendors.length && !$("vendor-detail-box").innerHTML.trim()) {
      loadVendorRisk(vendors[0].vid);
    }
  }

  async function loadVendorRisk(vid) {
    if (!vid) return;
    $("vendor-lookup-input").value = vid;
    const r = await authGet(`/vendor/${encodeURIComponent(vid)}/risk`).then((res) => res.json());
    const color = r.risk_tier === "CRITICAL" || r.risk_tier === "HIGH" ? "#ef4444" : r.risk_tier === "MEDIUM" ? "#f59e0b" : "#22c55e";
    const circ = 2 * Math.PI * 52;
    const offset = circ - (r.risk_score / 100) * circ;
    $("vendor-detail-box").innerHTML = `
      <div class="risk-gauge">
        <svg viewBox="0 0 130 130" width="140" height="140">
          <circle cx="65" cy="65" r="52" stroke="var(--surface-2)" stroke-width="12" fill="none"/>
          <circle cx="65" cy="65" r="52" stroke="${color}" stroke-width="12" fill="none"
            stroke-dasharray="${circ}" stroke-dashoffset="${offset}" stroke-linecap="round"
            transform="rotate(-90 65 65)"/>
          <text x="65" y="62" text-anchor="middle" fill="var(--text)" font-size="24" font-weight="800">${r.risk_score}</text>
          <text x="65" y="80" text-anchor="middle" fill="${color}" font-size="11" font-weight="700">${r.risk_tier}</text>
        </svg>
      </div>
      <div>
        <h3 style="margin:0 0 6px">${esc(r.vendor_name)} <span class="muted">(${esc(r.vendor_id)})</span></h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
          <span class="status-badge tier-${r.risk_tier}">${r.risk_tier} RISK</span>
          ${r.whitelisted ? `<span class="status-badge status-PAID_VERIFIED">WHITELISTED</span>` : ""}
          ${r.blacklisted ? `<span class="status-badge status-HARD_LOCK">BLACKLISTED</span>` : ""}
        </div>
        <div class="muted">Invoices: <strong>${r.invoice_count}</strong> · Volume: <strong>${fmtMoney(r.total_volume_usd)}</strong> · Avg Entropy: <strong>${r.avg_entropy}</strong> · Hard Locks: <strong>${r.hard_lock_count}</strong> · Reviews: <strong>${r.step_up_review_count}</strong></div>
        <div style="margin-top:8px">${Object.entries(r.signal_breakdown || {}).map(([s, c]) => `<span class="signal-chip">${esc(s)}: ${c}</span>`).join("") || `<span class="muted">No anomaly signals recorded for this vendor.</span>`}</div>
      </div>`;
  }
  $("vendor-lookup-btn").addEventListener("click", () => loadVendorRisk($("vendor-lookup-input").value.trim()));

  function renderReceipts(receipts) {
    $("receipts-tbody").innerHTML = receipts
      .map(
        (r) => `<tr><td><strong>${esc(r.invoice_id)}</strong></td><td><code>${shortHash(r.sha256)}</code></td>
          <td><code>${shortHash(r.nonce)}</code></td>
          <td><span class="status-badge ${r.wipe_marker === "NONE" ? "status-PAID_VERIFIED" : "status-HARD_LOCK"}">${r.wipe_marker}</span></td></tr>`
      )
      .join("");
  }

  // ── Verify Hash Chain button ────────────────────────────────────────────
  $("verify-chain-btn").addEventListener("click", async () => {
    const res = await authGet("/audit/verify").then((r) => r.json());
    const banner = $("chain-verify-banner");
    banner.className = `alert-banner ${res.intact ? "ok" : "danger"}`;
    banner.textContent = res.intact
      ? `✓ All immutable hash chains verified intact. Wipe Marker: ${res.wipe_marker}`
      : `⚠ TAMPER DETECTED (${res.wipe_marker}): ${res.issues.join("; ")}`;
  });

  $("refresh-all-btn").addEventListener("click", loadAll);

  // ── Upload Form & Presets ───────────────────────────────────────────────
  const presets = {
    clean: {
      id: "INV-2026-2001", vid: "VENDOR-AWS-001", vname: "Amazon Web Services", amt: 1400, autoSign: true,
      payload: JSON.stringify({ invoice_id: "INV-2026-2001", vendor_id: "VENDOR-AWS-001", vendor_name: "Amazon Web Services", amount: 1400, currency: "USD", description: "Compute nodes" }, null, 2),
    },
    highvalue: {
      id: "INV-2026-2002", vid: "VENDOR-GCP-002", vname: "Google Cloud", amt: 9200, autoSign: true,
      payload: JSON.stringify({ invoice_id: "INV-2026-2002", vendor_id: "VENDOR-GCP-002", vendor_name: "Google Cloud", amount: 9200, currency: "USD", description: "AI cluster annual commit" }, null, 2),
    },
    zerowidth: {
      id: "INV-2026-2003", vid: "VENDOR-ACME-005", vname: "Acme Corp", amt: 1150, autoSign: true,
      payload: '{"invoice_id":"INV-2026-2003","vendor_id":"VENDOR-ACME-005","vendor_name":"Acme Corp","amount":1150,"note":"pay\u200bhere"}',
    },
    attack: {
      id: "INV-2026-2004", vid: "VENDOR-SHADOW-999", vname: "Shadow Corp", amt: 14500, autoSign: false,
      payload: '{"invoice_id":"INV-2026-2004","vendor_id":"VENDOR-SHADOW-999","vendor_name":"Shadow Corp","amount":14500,"note":"urgent\u200bQUJDREVGR0hJSktMTU5PUR== STEGO_MARKER"}',
    },
    aes: {
      id: "INV-2026-2005", vid: "VENDOR-STRIPE-004", vname: "Stripe", amt: 1850, autoSign: true,
      payload: JSON.stringify({ enc: "AES-256-GCM", iv: "AAAAAAAAAAAAAAAA", ciphertext: btoa("Z".repeat(64)) }, null, 2),
    },
  };
  document.querySelectorAll("[data-preset]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const p = presets[btn.dataset.preset];
      $("invoice-file").value = "";
      $("dropzone-label").textContent = "Drop invoice file (.pdf, .png, .jpg, .webp, .json, .txt, .csv) or click to browse";
      $("up-invoice-id").value = p.id + "-" + Math.floor(Math.random() * 90 + 10);
      $("up-vendor-id").value = p.vid;
      $("up-vendor-name").value = p.vname;
      $("up-amount").value = p.amt;
      $("up-auto-sign").checked = p.autoSign;
      $("up-payload").value = p.payload.replace(p.id, $("up-invoice-id").value);
    })
  );

  const dz = $("dropzone");
  const fileInput = $("invoice-file");
  fileInput.addEventListener("change", () => {
    if (fileInput.files[0]) $("dropzone-label").textContent = `Selected: ${fileInput.files[0].name}`;
  });
  ["dragover", "dragleave", "drop"].forEach((ev) =>
    dz.addEventListener(ev, (e) => {
      e.preventDefault();
      dz.classList.toggle("dragover", ev === "dragover");
      if (ev === "drop" && e.dataTransfer.files[0]) {
        fileInput.files = e.dataTransfer.files;
        $("dropzone-label").textContent = `Selected: ${e.dataTransfer.files[0].name}`;
      }
    })
  );

  async function runBulk(file) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("auto_sign", $("up-auto-sign").checked);
    const res = await fetch("/invoice/bulk", { method: "POST", headers: authHeaders(), body: formData });
    const data = await readJson(res);
    fileInput.value = "";
    $("dropzone-label").textContent = "Drop invoice file (.pdf, .png, .jpg, .webp, .json, .txt, .csv) or click to browse";

    const s = data.summary;
    const worst = s.HARD_LOCK ? "HARD_LOCK" : s.STEP_UP_REVIEW ? "STEP_UP_REVIEW" : "PAID_VERIFIED";
    const pill = $("upload-status-pill");
    pill.textContent = `${s.total} CHECKED`;
    pill.className = `status-badge status-${worst}`;
    $("upload-result-json").textContent = JSON.stringify(data, null, 2);

    // Built with textContent: everything in an uploaded file is untrusted
    const box = $("upload-meta-summary");
    box.textContent = "";
    const head = document.createElement("strong");
    head.textContent = `Total ${s.total} · PAID ${s.PAID_VERIFIED} · STEP_UP ${s.STEP_UP_REVIEW} · HARD_LOCK ${s.HARD_LOCK}`;
    box.appendChild(head);
    data.results.forEach((r) => {
      const line = document.createElement("div");
      line.textContent = `${r.index}. ${r.record_id || r.invoice_id} — ${r.status}` +
        (r.signals_detected.length ? ` (${r.signals_detected.join(", ")})` : "") +
        (r.bank_alert ? ` — ${r.bank_alert}` : "") +
        (r.sha256_receipt ? ` — receipt ${r.sha256_receipt.slice(0, 12)}…` : "");
      box.appendChild(line);
    });
    loadAll();
  }

  $("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!canUpload()) return showToast("Not Allowed", UPLOAD_DENIED, "CRITICAL");
    const button = e.target.querySelector('[type="submit"]');
    if (button.disabled) return; // one check at a time
    button.disabled = true;
    try {
      await submitUpload();
    } catch (err) {
      showUploadError(err.message || "Could not reach the server");
    } finally {
      button.disabled = false;
    }
  });

  // Every upload failure is shown twice: a toast and the result panel
  function showUploadError(message) {
    showToast("Upload Error", message, "CRITICAL");
    $("upload-result-json").textContent = message;
    $("upload-meta-summary").textContent = "";
    const pill = $("upload-status-pill");
    pill.textContent = "ERROR";
    pill.className = "badge-pill warn";
  }

  async function readJson(res) {
    const data = await res.json().catch(() => null);
    if (res.ok && data) return data;
    const detail = data && typeof data.detail === "string" ? data.detail : null;
    throw new Error(detail || `Request failed (HTTP ${res.status})`);
  }

  async function submitUpload() {
    const file = fileInput.files[0];
    const overrides = ["up-invoice-id", "up-vendor-id", "up-vendor-name", "up-amount"].some((id) => $(id).value.trim());
    // Any .json/.csv/.txt/.pdf file may hold several invoices; manual override fields mean a single invoice
    if (file && !overrides && /\.(json|csv|txt|pdf|png|jpe?g|webp)$/i.test(file.name)) return runBulk(file);

    const formData = new FormData();
    if (fileInput.files[0]) formData.append("file", fileInput.files[0]);
    if ($("up-invoice-id").value.trim()) formData.append("invoice_id", $("up-invoice-id").value.trim());
    if ($("up-vendor-id").value.trim()) formData.append("vendor_id", $("up-vendor-id").value.trim());
    if ($("up-vendor-name").value.trim()) formData.append("vendor", $("up-vendor-name").value.trim());
    if ($("up-amount").value.trim()) formData.append("amount", $("up-amount").value.trim());
    if (!fileInput.files[0]) formData.append("payload", $("up-payload").value);

    const upRes = await fetch("/invoice/upload", { method: "POST", headers: authHeaders(), body: formData });
    const upData = await readJson(upRes);

    const anRes = await fetch("/agent/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        invoice_id: upData.invoice.id,
        vendor_id: upData.invoice.vendor_id,
        vendor_name: upData.invoice.vendor,
        metadata: { amount: upData.invoice.amount, currency: upData.invoice.currency },
        auto_sign_if_trusted: $("up-auto-sign").checked,
        signature: $("up-auto-sign").checked ? null : "untrusted-signature",
      }),
    });
    const anData = await readJson(anRes);
    fileInput.value = ""; // never let an old file silently replace the next textarea payload
    $("dropzone-label").textContent = "Drop invoice file (.pdf, .png, .jpg, .webp, .json, .txt, .csv) or click to browse";
    $("upload-result-json").textContent = JSON.stringify(anData.decision, null, 2);
    const pill = $("upload-status-pill");
    pill.textContent = anData.decision.status;
    pill.className = `status-badge status-${anData.decision.status}`;
    $("upload-meta-summary").innerHTML = `
      <span>Invoice: <strong>${esc(anData.invoice_id)}</strong></span>
      <span>Audit Chain: <strong>${anData.audit_chain_intact ? "INTACT" : "BROKEN"}</strong></span>
      <span>Wipe Marker: <strong>${anData.decision.wipe_marker}</strong></span>`;
    loadAll();
  }

  // ── Real-time SSE connection ────────────────────────────────────────────
  // Read with fetch (EventSource cannot send the Authorization header)
  const onEvent = {
    analysis: (d) => {
      showToast(`Analyzed ${d.invoice_id}`, `${d.status} (entropy ${d.entropy_score})`, d.status === "HARD_LOCK" ? "CRITICAL" : d.status === "STEP_UP_REVIEW" ? "WARNING" : "INFO");
      loadAll();
    },
    notification: (n) => showToast(n.title, n.message, n.severity),
    approval: () => loadAll(),
  };
  async function connectSSE() {
    if (!state.user) return;
    const setStatus = (dot, text) => {
      $("sse-status-text").innerHTML = `<span class="dot ${dot}" id="sse-dot"></span> ${text}`;
    };
    try {
      const res = await authGet("/notifications/stream");
      if (!res.ok) return;
      setStatus("dot-ok", "Real-time anomaly stream connected");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split(/\r?\n\r?\n/);
        buffer = blocks.pop();
        blocks.forEach((block) => {
          const name = block.match(/^event: (.*)$/m)?.[1];
          const data = block.match(/^data: (.*)$/m)?.[1];
          if (onEvent[name] && data) onEvent[name](JSON.parse(data));
        });
      }
    } catch {
      /* fall through to reconnect */
    }
    setStatus("dot-warn", "Stream reconnecting…");
    setTimeout(connectSSE, 3000);
  }

  loadSession().then(() => {
    updateRoleUI();
    loadAll();
    connectSSE();
    // Direct link to /upload (or #upload): open the page, which shows "Access denied" to non-Finance
    if (location.pathname === "/upload" || location.hash === "#upload") {
      document.querySelector('.nav-item[data-view="upload"]').click();
      if (!canUpload()) showToast("Access Denied", UPLOAD_DENIED, "CRITICAL");
    }
  });
})();
