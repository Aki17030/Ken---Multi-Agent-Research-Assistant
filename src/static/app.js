const navResearch = document.getElementById("nav-research");
const navArchive = document.getElementById("nav-archive");
const brandLink = document.getElementById("brand-link");
const archiveCount = document.getElementById("archive-count");

const viewResearch = document.getElementById("view-research");
const viewArchive = document.getElementById("view-archive");
const reportSection = document.getElementById("report-section");

const form = document.getElementById("research-form");
const topicInput = document.getElementById("topic-input");
const topicCount = document.getElementById("topic-count");
const analystsSelect = document.getElementById("analysts-select");
const turnsSelect = document.getElementById("turns-select");
const autoApproveCheckbox = document.getElementById("auto-approve-checkbox");
const startBtn = document.getElementById("start-btn");

const progressSection = document.getElementById("progress-section");
const runTopicLabel = document.getElementById("run-topic-label");
const statusBadge = document.getElementById("status-badge");
const stepsTimeline = document.getElementById("steps-timeline");
const errorBanner = document.getElementById("error-banner");

const approvalSection = document.getElementById("approval-section");
const analystsGrid = document.getElementById("analysts-grid");
const feedbackInput = document.getElementById("feedback-input");
const reviseBtn = document.getElementById("revise-btn");
const approveBtn = document.getElementById("approve-btn");

const reportSheet = document.getElementById("report-sheet");
const reportTitle = document.getElementById("report-title");
const reportMeta = document.getElementById("report-meta");
const reportBody = document.getElementById("report-body");
const downloadMdBtn = document.getElementById("download-md-btn");
const backToArchiveBtn = document.getElementById("back-to-archive-btn");
const surfacePaperBtn = document.getElementById("surface-paper-btn");
const surfaceDarkBtn = document.getElementById("surface-dark-btn");

const readingProgress = document.getElementById("reading-progress");
const readingProgressBar = document.getElementById("reading-progress-bar");

const reportsList = document.getElementById("reports-list");
const refreshReportsBtn = document.getElementById("refresh-reports-btn");
const envStatus = document.getElementById("env-status");

const themeToggle = document.getElementById("theme-toggle");
const themeLabel = document.getElementById("theme-label");

let activeRunId = null;
let pollTimer = null;

function setView(mode) {
  viewResearch.classList.toggle("hidden", mode !== "research");
  viewArchive.classList.toggle("hidden", mode !== "archive");
  navResearch.classList.toggle("active", mode === "research");
  navArchive.classList.toggle("active", mode === "archive");
  if (mode !== "reader") {
    reportSection.classList.add("hidden");
    readingProgress.classList.add("hidden");
  }
}

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function extractSourcesMap(markdown) {
  const sources = {};
  const lines = markdown.split(/\r?\n/);
  let inSources = false;
  for (const line of lines) {
    if (/^##\s+Sources/i.test(line.trim())) {
      inSources = true;
      continue;
    }
    if (inSources && /^##\s+/.test(line.trim())) {
      break;
    }
    if (inSources) {
      const match = line.match(/^\s*\[(\d+)\]\s*(https?:\/\/\S+)/);
      if (match) {
        sources[match[1]] = match[2];
      }
    }
  }
  return sources;
}

function renderInlineMarkdown(escapedLine, sourcesMap) {
  let html = escapedLine;
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(
    /\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
  );
  html = html.replace(/(^|[\s>])(https?:\/\/[^\s<]+)/g, (m, prefix, url) => {
    return `${prefix}<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`;
  });
  html = html.replace(/\[(\d+)\](?!\()/g, (full, num) => {
    const url = sourcesMap[num];
    if (url) {
      return `<a class="citation-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(url)}">[${num}]</a>`;
    }
    return `<a class="citation-link" href="#source-${num}">[${num}]</a>`;
  });
  return html;
}

function renderMarkdown(markdown) {
  const sourcesMap = extractSourcesMap(markdown);
  const lines = markdown.split(/\r?\n/);
  const out = [];
  let inList = false;

  const closeList = () => {
    if (inList) {
      out.push("</ul>");
      inList = false;
    }
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      closeList();
      continue;
    }
    if (trimmed === "---") {
      closeList();
      out.push("<hr />");
      continue;
    }
    if (trimmed.startsWith("### ")) {
      closeList();
      out.push(`<h3>${renderInlineMarkdown(escapeHtml(trimmed.slice(4)), sourcesMap)}</h3>`);
      continue;
    }
    if (trimmed.startsWith("## ")) {
      closeList();
      out.push(`<h2>${renderInlineMarkdown(escapeHtml(trimmed.slice(3)), sourcesMap)}</h2>`);
      continue;
    }
    if (trimmed.startsWith("# ")) {
      closeList();
      out.push(`<h1>${renderInlineMarkdown(escapeHtml(trimmed.slice(2)), sourcesMap)}</h1>`);
      continue;
    }
    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      if (!inList) {
        out.push("<ul>");
        inList = true;
      }
      out.push(`<li>${renderInlineMarkdown(escapeHtml(trimmed.slice(2)), sourcesMap)}</li>`);
      continue;
    }

    closeList();
    const sourceMatch = trimmed.match(/^\[(\d+)\]\s*(.+)$/);
    if (sourceMatch) {
      out.push(
        `<p id="source-${sourceMatch[1]}">${renderInlineMarkdown(escapeHtml(trimmed), sourcesMap)}</p>`
      );
    } else {
      out.push(`<p>${renderInlineMarkdown(escapeHtml(trimmed), sourcesMap)}</p>`);
    }
  }
  closeList();
  return out.join("\n");
}

function showReport(metadata, content) {
  viewResearch.classList.add("hidden");
  viewArchive.classList.add("hidden");
  reportSection.classList.remove("hidden");
  readingProgress.classList.remove("hidden");

  reportTitle.textContent = metadata.topic || "Research Report";
  const created = metadata.created_at ? new Date(metadata.created_at).toLocaleDateString() : "";
  reportMeta.textContent = [
    created,
    metadata.analysts_count ? `${metadata.analysts_count} analysts` : "",
    metadata.model_id || "",
  ]
    .filter(Boolean)
    .join(" · ");

  if (metadata.report_id) {
    downloadMdBtn.href = `/api/reports/${encodeURIComponent(metadata.report_id)}/download`;
    downloadMdBtn.classList.remove("hidden");
  } else {
    downloadMdBtn.classList.add("hidden");
  }

  reportBody.innerHTML = renderMarkdown(content);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

const STEP_LABELS = {
  create_analysts: "Analysts generated",
  human_feedback: "Awaiting review",
  "human_feedback (auto-approved)": "Panel auto-approved",
  conduct_interview: "Interview completed",
  write_report: "Body drafted",
  write_introduction: "Introduction drafted",
  write_conclusion: "Conclusion drafted",
  finalize_report: "Report finalized",
};

function formatStepLabel(step) {
  return STEP_LABELS[step] || step;
}

function renderRunState(run) {
  progressSection.classList.remove("hidden");
  runTopicLabel.textContent = run.topic;
  statusBadge.textContent =
    run.status === "running" ? "running…" : run.status.replace("_", " ");

  stepsTimeline.innerHTML = "";
  for (const item of run.completed_steps || []) {
    const chip = document.createElement("span");
    chip.className = "step-chip";
    chip.textContent = formatStepLabel(item.step);
    stepsTimeline.appendChild(chip);
  }

  if (run.status === "failed" && run.error) {
    errorBanner.textContent = `Error: ${run.error}`;
    errorBanner.classList.remove("hidden");
  } else {
    errorBanner.classList.add("hidden");
  }

  if (run.status === "awaiting_approval") {
    approvalSection.classList.remove("hidden");
    analystsGrid.innerHTML = "";
    for (const analyst of run.analysts || []) {
      const row = document.createElement("div");
      row.className = "analyst-row";
      row.innerHTML = `
        <div>
          <h3 class="analyst-name">${escapeHtml(analyst.name || "Analyst")}</h3>
          <div class="analyst-meta font-meta">${escapeHtml(analyst.role || "")} · ${escapeHtml(analyst.affiliation || "")}</div>
        </div>
        <p class="analyst-desc">${escapeHtml(analyst.description || "")}</p>
      `;
      analystsGrid.appendChild(row);
    }
  } else {
    approvalSection.classList.add("hidden");
  }

  if (run.status === "completed" && run.final_report) {
    loadReports();
    showReport(
      {
        report_id: run.report_id,
        topic: run.topic,
        created_at: run.updated_at,
        analysts_count: (run.analysts || []).length || run.max_analysts,
      },
      run.final_report
    );
  }
}

async function pollRun() {
  if (!activeRunId) return;
  try {
    const resp = await fetch(`/api/runs/${encodeURIComponent(activeRunId)}`);
    if (!resp.ok) return;
    const run = await resp.json();
    renderRunState(run);

    if (run.status === "completed" || run.status === "failed") {
      clearInterval(pollTimer);
      pollTimer = null;
      startBtn.disabled = false;
    } else if (run.status === "awaiting_approval") {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  } catch (err) {
    console.error("Polling error", err);
  }
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(pollRun, 1500);
}

async function submitFeedback({ approved, feedback }) {
  if (!activeRunId) return;
  approveBtn.disabled = true;
  reviseBtn.disabled = true;
  try {
    const resp = await fetch(`/api/runs/${encodeURIComponent(activeRunId)}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved, feedback }),
    });
    if (!resp.ok) {
      const err = await resp.json();
      alert(err.detail || "Failed to submit feedback");
      return;
    }
    const run = await resp.json();
    feedbackInput.value = "";
    startBtn.disabled = true;
    renderRunState(run);
    startPolling();
  } finally {
    approveBtn.disabled = false;
    reviseBtn.disabled = false;
  }
}

async function loadReports() {
  try {
    const resp = await fetch("/api/reports");
    if (!resp.ok) return;
    const data = await resp.json();
    const reports = data.reports || [];
    archiveCount.textContent = String(reports.length);

    if (reports.length === 0) {
      reportsList.innerHTML = '<p class="font-meta muted" style="padding:1.5rem 0;">No saved reports yet.</p>';
      return;
    }
    reportsList.innerHTML = "";
    reports.forEach((r, index) => {
      const btn = document.createElement("button");
      btn.className = "archive-row";
      const num = String(reports.length - index).padStart(2, "0");
      btn.innerHTML = `
        <span class="archive-num font-meta">${num}</span>
        <span class="archive-title">${escapeHtml(r.topic)}</span>
        <span class="archive-date font-meta">${new Date(r.created_at).toLocaleDateString()}</span>
      `;
      btn.addEventListener("click", () => openReport(r.report_id));
      reportsList.appendChild(btn);
    });
  } catch (err) {
    console.error("Failed to load reports", err);
  }
}

async function openReport(reportId) {
  const resp = await fetch(`/api/reports/${encodeURIComponent(reportId)}`);
  if (!resp.ok) return;
  const data = await resp.json();
  showReport(data.metadata, data.content);
}

async function loadHealth() {
  try {
    const resp = await fetch("/health");
    if (!resp.ok) return;
    const data = await resp.json();
    envStatus.textContent = `${data.region} · ${data.storage}`;
  } catch {
    envStatus.textContent = "offline";
  }
}

// Navigation
navResearch.addEventListener("click", (e) => {
  e.preventDefault();
  setView("research");
});
brandLink.addEventListener("click", (e) => {
  e.preventDefault();
  setView("research");
});
navArchive.addEventListener("click", (e) => {
  e.preventDefault();
  loadReports();
  setView("archive");
});
backToArchiveBtn.addEventListener("click", () => {
  loadReports();
  setView("archive");
});

// Reading surface toggle (Paper vs Obsidian)
surfacePaperBtn.addEventListener("click", () => {
  reportSheet.classList.add("paper-surface");
  reportSheet.classList.remove("obsidian-surface");
  surfacePaperBtn.classList.add("active");
  surfaceDarkBtn.classList.remove("active");
});
surfaceDarkBtn.addEventListener("click", () => {
  reportSheet.classList.remove("paper-surface");
  reportSheet.classList.add("obsidian-surface");
  surfaceDarkBtn.classList.add("active");
  surfacePaperBtn.classList.remove("active");
});

// Theme toggle (Obsidian vs Paper canvas)
themeToggle.addEventListener("click", () => {
  const isPaper = document.documentElement.classList.toggle("theme-paper");
  themeLabel.textContent = isPaper ? "Obsidian" : "Paper";
  localStorage.setItem("ken-theme", isPaper ? "paper" : "obsidian");
});
if (localStorage.getItem("ken-theme") === "paper") {
  document.documentElement.classList.add("theme-paper");
  themeLabel.textContent = "Obsidian";
}

// Scroll progress bar
window.addEventListener(
  "scroll",
  () => {
    if (reportSection.classList.contains("hidden")) return;
    const docHeight = document.documentElement.scrollHeight - window.innerHeight;
    const pct = docHeight > 0 ? Math.min(100, Math.max(0, (window.scrollY / docHeight) * 100)) : 0;
    readingProgressBar.style.width = `${pct}%`;
  },
  { passive: true }
);

topicInput.addEventListener("input", () => {
  topicCount.textContent = `${topicInput.value.length} / 500`;
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const topic = topicInput.value.trim();
  if (topic.length < 5) return;

  startBtn.disabled = true;
  reportSection.classList.add("hidden");
  approvalSection.classList.add("hidden");

  try {
    const resp = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic,
        max_analysts: Number(analystsSelect.value),
        max_num_turns: Number(turnsSelect.value),
        auto_approve: autoApproveCheckbox.checked,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      alert(data.detail || "Failed to start research run");
      startBtn.disabled = false;
      return;
    }
    activeRunId = data.run_id;
    renderRunState(data);
    startPolling();
  } catch {
    alert("Network error starting research run.");
    startBtn.disabled = false;
  }
});

approveBtn.addEventListener("click", () => submitFeedback({ approved: true, feedback: "approved" }));
reviseBtn.addEventListener("click", () => {
  const text = feedbackInput.value.trim();
  if (!text) {
    alert("Enter revision feedback or click Approve & Run Interviews.");
    return;
  }
  submitFeedback({ approved: false, feedback: text });
});

refreshReportsBtn.addEventListener("click", loadReports);

loadHealth();
loadReports();
