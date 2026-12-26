(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const STATUS_FILTERS = ["ALL", "SUCCESS", "PARTIAL", "FAILED", "INTERRUPTED"];
  const STATUS_COLORS = {
    SUCCESS: "#34d399",
    PARTIAL: "#fbbf24",
    FAILED: "#fb7185",
    INTERRUPTED: "#f97316",
    RUNNING: "#38bdf8",
    PENDING: "#94a3b8",
  };

  const state = {
    statusFilter: "ALL",
    modeFilter: "all",
    search: "",
    workflows: [],
    selectedId: null,
    selectedReport: "",
    selectedReportFilename: "report.md",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    }
    return node;
  }

  function clear(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function badgeClass(status) {
    const s = String(status || "").toUpperCase();
    if (s === "SUCCESS" || s === "VERIFIED" || s === "PASS") {
      return "badge badge-ok";
    }
    if (s === "PARTIAL" || s === "LEGACY_VALID" || s === "LEGACY" || s === "INTERRUPTED") {
      return "badge badge-warn";
    }
    if (s === "FAILED" || s === "TAMPERED" || s === "FAIL" || s === "INCOMPLETE") {
      return "badge badge-err";
    }
    if (s === "RUNNING") {
      return "badge badge-info";
    }
    return "badge badge-muted";
  }

  function shortHash(value) {
    if (!value) {
      return "not sealed";
    }
    return value.length > 20 ? value.slice(0, 12) + "…" + value.slice(-6) : value;
  }

  function fmtCost(value) {
    const num = Number(value || 0);
    return "$" + num.toFixed(4);
  }

  function fmtDuration(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
      return "—";
    }
    return Number(value).toFixed(2) + "s";
  }

  async function fetchJson(url) {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || "Request failed: " + res.status);
    }
    return data;
  }

  function applyTheme(theme) {
    const next = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    const btn = document.getElementById("btn-theme");
    btn.textContent = next === "dark" ? "Light Mode" : "Dark Mode";
    try {
      localStorage.setItem("pat_theme", next);
    } catch (_err) {
      // ignore storage errors in restricted contexts
    }
  }

  function renderStatusPills() {
    const container = document.getElementById("status-pills");
    clear(container);
    STATUS_FILTERS.forEach((status) => {
      const btn = el("button", "filter-pill" + (state.statusFilter === status ? " active" : ""), status);
      btn.type = "button";
      btn.addEventListener("click", () => {
        state.statusFilter = status;
        renderStatusPills();
        loadWorkflows();
      });
      container.appendChild(btn);
    });
  }

  function renderStats(stats) {
    document.getElementById("kpi-total").textContent = String(stats.total_workflows);
    const seq = (stats.by_mode && stats.by_mode.sequential) || 0;
    const par = (stats.by_mode && stats.by_mode.parallel) || 0;
    document.getElementById("kpi-modes").textContent = seq + " sequential · " + par + " parallel";

    document.getElementById("kpi-success").textContent = Number(stats.success_rate_pct || 0).toFixed(1) + "%";
    const okCount = (stats.by_status && stats.by_status.SUCCESS) || 0;
    const partialCount = (stats.by_status && stats.by_status.PARTIAL) || 0;
    document.getElementById("kpi-status-meta").textContent = okCount + " success · " + partialCount + " partial";

    const dur = stats.duration || {};
    document.getElementById("kpi-duration").textContent = fmtDuration(dur.avg_seconds || 0);
    document.getElementById("kpi-p95").textContent = "p50 " + fmtDuration(dur.p50_seconds || 0) + " · p95 " + fmtDuration(dur.p95_seconds || 0);

    document.getElementById("kpi-cost").textContent = fmtCost(stats.total_cost_usd || 0);
    document.getElementById("kpi-tokens").textContent = Number(stats.total_tokens || 0).toLocaleString() + " total tokens";

    const ig = stats.integrity || {};
    const verified = ig.verified || 0;
    const tampered = ig.tampered || 0;
    document.getElementById("kpi-verified").textContent = verified + " / " + stats.total_workflows;
    const igCard = document.getElementById("kpi-integrity-card");
    if (tampered > 0) {
      igCard.classList.add("alert");
      document.getElementById("kpi-tamper").textContent = tampered + " TAMPER ALERT(S)";
    } else {
      igCard.classList.remove("alert");
      document.getElementById("kpi-tamper").textContent = (ig.legacy_valid || 0) + " legacy · 0 tampered";
    }

    renderAgentChart(stats.agents || {});
    renderStatusDistribution(stats.by_status || {}, stats.total_workflows || 0);
  }

  function renderAgentChart(agents) {
    const host = document.getElementById("agent-chart");
    clear(host);
    const names = Object.keys(agents);
    if (!names.length) {
      host.appendChild(el("p", "muted", "No agent execution telemetry recorded yet."));
      return;
    }

    const rowH = 38;
    const padTop = 10;
    const height = padTop * 2 + names.length * rowH;
    const width = 620;
    const labelW = 110;
    const barMaxW = 310;
    const maxDur = Math.max(
      0.5,
      ...names.map((n) => Number(agents[n].avg_duration_seconds || 0))
    );

    const svg = svgEl("svg", { viewBox: "0 0 " + width + " " + height, role: "img", "aria-label": "Per-agent latency chart" });
    names.forEach((name, idx) => {
      const m = agents[name];
      const y = padTop + idx * rowH;
      const avg = Number(m.avg_duration_seconds || 0);
      const barW = Math.max(4, Math.round((avg / maxDur) * barMaxW));
      const color = m.success_rate_pct >= 99 ? "#34d399" : m.success_rate_pct >= 50 ? "#fbbf24" : "#fb7185";

      const label = svgEl("text", { x: 4, y: y + 20, fill: "currentColor", "font-size": 12.5, "font-weight": 600 });
      label.textContent = name;
      svg.appendChild(label);

      svg.appendChild(svgEl("rect", {
        x: labelW,
        y: y + 7,
        width: barMaxW,
        height: 16,
        rx: 8,
        fill: "rgba(148, 163, 184, 0.18)",
      }));
      svg.appendChild(svgEl("rect", {
        x: labelW,
        y: y + 7,
        width: barW,
        height: 16,
        rx: 8,
        fill: color,
      }));

      const meta = svgEl("text", { x: labelW + barMaxW + 12, y: y + 20, fill: "currentColor", "font-size": 11.5, opacity: 0.85 });
      meta.textContent = avg.toFixed(2) + "s · " + Number(m.success_rate_pct || 0).toFixed(0) + "% ok · " + m.retries + " retry";
      svg.appendChild(meta);
    });
    host.appendChild(svg);
  }

  function renderStatusDistribution(byStatus, total) {
    const bar = document.getElementById("status-bar");
    const legend = document.getElementById("status-legend");
    clear(bar);
    clear(legend);

    const keys = Object.keys(byStatus);
    if (!total || !keys.length) {
      legend.appendChild(el("span", "muted", "No workflows recorded."));
      return;
    }

    keys.forEach((status) => {
      const count = byStatus[status];
      const pct = (count / total) * 100;
      const seg = el("div", "status-segment");
      seg.style.width = pct.toFixed(2) + "%";
      seg.style.background = STATUS_COLORS[status] || "#94a3b8";
      seg.title = status + ": " + count;
      bar.appendChild(seg);

      const item = el("div", "legend-item");
      const left = el("span", "legend-left");
      const dot = el("span", "dot");
      dot.style.background = STATUS_COLORS[status] || "#94a3b8";
      left.appendChild(dot);
      left.appendChild(el("span", "", status));
      item.appendChild(left);
      item.appendChild(el("strong", "", count + " (" + pct.toFixed(0) + "%)"));
      legend.appendChild(item);
    });
  }

  function renderConfig(cfg) {
    const container = document.getElementById("config-content");
    clear(container);

    const agentBox = el("div", "config-box");
    agentBox.appendChild(el("h3", "", "Configured Agents (" + cfg.agents.length + ")"));
    const aList = el("div", "kv-list");
    if (!cfg.agents.length) {
      aList.appendChild(el("span", "muted", "No enabled agents in config/agents.yaml"));
    } else {
      cfg.agents.forEach((a) => {
        const row = el("div", "kv-row");
        row.appendChild(el("strong", "", a.id));
        row.appendChild(el("span", "muted", a.adapter + " · " + a.source));
        aList.appendChild(row);
      });
    }
    agentBox.appendChild(aList);

    const limitBox = el("div", "config-box");
    limitBox.appendChild(el("h3", "", "Execution Limits"));
    const lList = el("div", "kv-list");
    Object.entries({
      "Synthesis agent": cfg.synthesis_agent || "(assemble)",
      "Max agents": cfg.limits.max_agents,
      "Max retries": cfg.limits.max_retries,
      "Parallel allowed": cfg.limits.allow_parallel_execution ? "Yes" : "No",
      "Timeout": cfg.limits.timeout_seconds + "s",
    }).forEach(([k, v]) => {
      const row = el("div", "kv-row");
      row.appendChild(el("span", "muted", k));
      row.appendChild(el("strong", "", String(v)));
      lList.appendChild(row);
    });
    limitBox.appendChild(lList);

    const secBox = el("div", "config-box");
    secBox.appendChild(el("h3", "", "Security & Logging Policy"));
    const sList = el("div", "kv-list");
    Object.entries({
      "Restrict workspace": cfg.security.restrict_workspace ? "Enabled" : "Off",
      "Secret content scan": cfg.security.scan_secret_content ? "Enabled" : "Off",
      "Log prompts": cfg.security.include_prompt_in_logs ? "Yes" : "Redacted",
      "Log raw output": cfg.security.include_raw_output_in_logs ? "Yes" : "Redacted",
    }).forEach(([k, v]) => {
      const row = el("div", "kv-row");
      row.appendChild(el("span", "muted", k));
      row.appendChild(el("strong", "", String(v)));
      sList.appendChild(row);
    });
    secBox.appendChild(sList);

    container.appendChild(agentBox);
    container.appendChild(limitBox);
    container.appendChild(secBox);
  }

  function renderWorkflowList() {
    const list = document.getElementById("workflow-list");
    clear(list);
    document.getElementById("workflow-count").textContent = state.workflows.length + " item(s)";

    if (!state.workflows.length) {
      list.appendChild(el("div", "empty-state", "No workflows match the active filter."));
      return;
    }

    state.workflows.forEach((wf) => {
      const classes = ["wf-card"];
      if (wf.workflow_id === state.selectedId) {
        classes.push("selected");
      }
      if (wf.integrity_status === "TAMPERED") {
        classes.push("tampered");
      }
      const card = el("button", classes.join(" "));
      card.type = "button";
      card.setAttribute("role", "option");
      card.setAttribute("aria-selected", wf.workflow_id === state.selectedId ? "true" : "false");

      const top = el("div", "wf-card-top");
      top.appendChild(el("span", "wf-id", wf.workflow_id));
      top.appendChild(el("span", badgeClass(wf.status), wf.status));
      card.appendChild(top);

      card.appendChild(el("span", "wf-task", wf.task || "(empty task)"));

      const badges = el("div", "wf-badges");
      badges.appendChild(el("span", badgeClass(wf.integrity_status), wf.integrity_status));
      badges.appendChild(el("span", "badge badge-muted", wf.execution_mode));
      badges.appendChild(el("span", "muted small", wf.succeeded_agents + "/" + wf.agent_count + " agents · " + fmtCost(wf.cost_usd)));
      card.appendChild(badges);

      card.addEventListener("click", () => selectWorkflow(wf.workflow_id));
      list.appendChild(card);
    });
  }

  function renderIntegrityLayers(verification) {
    const grid = document.getElementById("integrity-layers");
    clear(grid);
    document.getElementById("verify-timestamp").textContent =
      "Verified: " + (verification.verified_at || "now").replace("T", " ").slice(0, 19);

    const detailBadge = document.getElementById("detail-integrity");
    detailBadge.className = badgeClass(verification.status);
    detailBadge.textContent = verification.status;

    const layers = verification.layers || {};
    const defs = [
      {
        title: "Layer 1 · State Manifest",
        data: layers.state_manifest || {},
        hash: (layers.state_manifest || {}).actual_sha256 || (layers.state_manifest || {}).expected_sha256,
      },
      {
        title: "Layer 2 · Agent Results",
        data: layers.agent_results || {},
        hash: Object.keys((layers.agent_results || {}).agents || {}).length + " agent file(s) checked",
      },
      {
        title: "Layer 3 · Final Report",
        data: layers.final_report || {},
        hash: (layers.final_report || {}).actual_sha256 || (layers.final_report || {}).expected_sha256,
      },
    ];

    defs.forEach((def) => {
      const st = def.data.status || "SKIPPED";
      const cls = ["layer-card"];
      if (st === "PASS") {
        cls.push("pass");
      } else if (st === "FAIL" || st === "INCOMPLETE") {
        cls.push("fail");
      }
      const card = el("div", cls.join(" "));
      const top = el("div", "wf-card-top");
      top.appendChild(el("strong", "small", def.title));
      top.appendChild(el("span", badgeClass(st), st));
      card.appendChild(top);

      card.appendChild(el("div", "hash-line", String(def.hash || "").includes("file(s)") ? def.hash : "SHA-256: " + shortHash(def.hash)));

      const issues = def.data.issues || [];
      if (issues.length) {
        const ul = el("ul", "issue-list");
        issues.forEach((msg) => ul.appendChild(el("li", "", msg)));
        card.appendChild(ul);
      }
      grid.appendChild(card);
    });
  }

  function renderWorkflowDetail(detail, reportData) {
    document.getElementById("detail-empty").classList.add("hidden");
    document.getElementById("detail-content").classList.remove("hidden");

    const wf = detail.workflow;
    const summary = detail.summary;
    document.getElementById("detail-id").textContent = wf.workflow_id;
    const stBadge = document.getElementById("detail-status");
    stBadge.className = badgeClass(wf.status);
    stBadge.textContent = wf.status;
    document.getElementById("detail-task").textContent = wf.task || "(empty task)";
    document.getElementById("detail-meta").textContent =
      "Mode: " + summary.execution_mode +
      " · Duration: " + fmtDuration(summary.duration_seconds) +
      " · Cost: " + fmtCost(summary.cost_usd) +
      " · Updated: " + String(wf.updated_at || "").replace("T", " ").slice(0, 19);

    renderIntegrityLayers(detail.verification);

    const synth = wf.synthesis || {};
    document.getElementById("synth-meta").textContent =
      synth.duration_seconds !== null && synth.duration_seconds !== undefined
        ? "Synthesis: " + fmtDuration(synth.duration_seconds) + " · " + fmtCost(synth.cost_usd || 0)
        : "Synthesis: skipped / unavailable";

    const timeline = document.getElementById("agent-timeline");
    clear(timeline);
    const agentResults = detail.agent_results || {};
    Object.entries(wf.agents || {}).forEach(([agentId, aState]) => {
      const card = el("article", "agent-card");
      const head = el("div", "agent-card-head");
      const left = el("div", "detail-id-row");
      left.appendChild(el("span", "agent-name", agentId));
      left.appendChild(el("span", badgeClass(aState.status), aState.status));
      head.appendChild(left);

      const m = aState.metrics || {};
      head.appendChild(el(
        "span",
        "muted small",
        "attempts: " + (m.attempts || 0) +
        " · " + fmtDuration(m.duration_seconds) +
        " · " + fmtCost(m.cost_usd || 0)
      ));
      card.appendChild(head);

      if (aState.error) {
        card.appendChild(el("p", "small", "Error: " + aState.error));
      }
      const resObj = agentResults[agentId];
      if (resObj && resObj.summary) {
        card.appendChild(el("p", "small", resObj.summary));
        if (Array.isArray(resObj.findings) && resObj.findings.length) {
          const ul = el("ul", "agent-findings");
          resObj.findings.slice(0, 4).forEach((f) => ul.appendChild(el("li", "", f)));
          card.appendChild(ul);
        }
      }
      timeline.appendChild(card);
    });

    const viewer = document.getElementById("report-viewer");
    if (reportData && reportData.content) {
      state.selectedReport = reportData.content;
      state.selectedReportFilename = reportData.filename || (wf.workflow_id + ".md");
      viewer.textContent = reportData.content;
    } else {
      state.selectedReport = "";
      state.selectedReportFilename = wf.workflow_id + ".md";
      viewer.textContent = "No final synthesized report available for this workflow.";
    }
  }

  async function selectWorkflow(workflowId) {
    state.selectedId = workflowId;
    renderWorkflowList();
    try {
      const detail = await fetchJson("/api/workflows/" + encodeURIComponent(workflowId));
      let reportData = null;
      if (detail.summary && detail.summary.has_report) {
        reportData = await fetchJson("/api/workflows/" + encodeURIComponent(workflowId) + "/report").catch(() => null);
      }
      renderWorkflowDetail(detail, reportData);
    } catch (err) {
      const viewer = document.getElementById("report-viewer");
      viewer.textContent = "Failed to load workflow: " + err.message;
    }
  }

  async function loadWorkflows() {
    const params = new URLSearchParams();
    if (state.statusFilter !== "ALL") {
      params.set("status", state.statusFilter);
    }
    if (state.modeFilter !== "all") {
      params.set("mode", state.modeFilter);
    }
    if (state.search.trim()) {
      params.set("q", state.search.trim());
    }
    const qs = params.toString();
    const data = await fetchJson("/api/workflows" + (qs ? "?" + qs : ""));
    state.workflows = data.workflows || [];
    renderWorkflowList();

    if (state.workflows.length) {
      const stillPresent = state.workflows.some((w) => w.workflow_id === state.selectedId);
      if (!stillPresent) {
        await selectWorkflow(state.workflows[0].workflow_id);
      }
    } else {
      state.selectedId = null;
      document.getElementById("detail-content").classList.add("hidden");
      document.getElementById("detail-empty").classList.remove("hidden");
    }
  }

  async function loadAll() {
    try {
      const [health, stats, cfg] = await Promise.all([
        fetchJson("/api/health"),
        fetchJson("/api/stats"),
        fetchJson("/api/config"),
      ]);
      const pill = document.getElementById("mode-pill");
      pill.textContent = health.demo_mode ? "Demo Mode" : "Live Mode";
      pill.className = "pill " + (health.demo_mode ? "pill-warn" : "pill-ok");
      document.getElementById("server-info").textContent =
        "Python " + health.python_version + " · " + health.workflow_count + " workflow(s)";
      renderStats(stats);
      renderConfig(cfg);
      await loadWorkflows();
    } catch (err) {
      document.getElementById("mode-pill").textContent = "API Error";
      document.getElementById("mode-pill").className = "pill pill-err";
    }
  }

  function wireEvents() {
    document.getElementById("btn-refresh").addEventListener("click", () => loadAll());
    document.getElementById("btn-theme").addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "dark";
      applyTheme(current === "dark" ? "light" : "dark");
    });
    document.getElementById("btn-config").addEventListener("click", () => {
      document.getElementById("config-drawer").classList.toggle("hidden");
    });
    document.getElementById("btn-close-config").addEventListener("click", () => {
      document.getElementById("config-drawer").classList.add("hidden");
    });
    document.getElementById("mode-filter").addEventListener("change", (ev) => {
      state.modeFilter = ev.target.value;
      loadWorkflows();
    });
    let searchTimer = null;
    document.getElementById("search-input").addEventListener("input", (ev) => {
      state.search = ev.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadWorkflows(), 150);
    });
    document.getElementById("btn-reverify").addEventListener("click", async () => {
      if (!state.selectedId) {
        return;
      }
      const ver = await fetchJson("/api/workflows/" + encodeURIComponent(state.selectedId) + "/verify");
      renderIntegrityLayers(ver);
      await loadWorkflows();
    });
    document.getElementById("btn-copy-report").addEventListener("click", async () => {
      if (!state.selectedReport) {
        return;
      }
      try {
        await navigator.clipboard.writeText(state.selectedReport);
        const btn = document.getElementById("btn-copy-report");
        btn.textContent = "Copied!";
        setTimeout(() => { btn.textContent = "Copy"; }, 1200);
      } catch (_err) {
        // clipboard unavailable in headless contexts
      }
    });
    document.getElementById("btn-download-report").addEventListener("click", () => {
      if (!state.selectedReport) {
        return;
      }
      const blob = new Blob([state.selectedReport], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = state.selectedReportFilename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
  }

  let savedTheme = "dark";
  try {
    savedTheme = localStorage.getItem("pat_theme") || "dark";
  } catch (_err) {
    savedTheme = "dark";
  }
  applyTheme(savedTheme);
  renderStatusPills();
  wireEvents();
  loadAll();
})();
