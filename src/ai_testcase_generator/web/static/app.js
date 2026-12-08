const state = {
  projects: [],
  currentProjectId: null,
  activeTab: "dashboard",
  suites: [],
  selectedSuiteId: null,
  androidSubtab: "devices",
  androidPages: [],
  androidFlows: [],
  androidScripts: [],
  selectedAndroidScriptId: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function showToast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 3500);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function setFeedback(selector, type, message) {
  const el = $(selector);
  if (!el) return;
  if (!message) {
    el.className = "form-feedback hidden";
    el.textContent = "";
    return;
  }
  el.className = `form-feedback ${type}`;
  el.textContent = message;
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail)) {
        detail = body.detail
          .map((item) => {
            const loc = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
            return loc ? `${loc}: ${item.msg}` : item.msg || JSON.stringify(item);
          })
          .join("；");
      }
    } catch (_) {}
    throw new Error(detail);
  }
  if (res.status === 204) return null;
  return res.json();
}

async function loadHealth() {
  try {
    const info = await api("/api/health");
    const badge = $("#health-badge");
    badge.textContent = `v${info.version} · ${info.ai_provider}`;
    badge.className = "badge badge-ok";
  } catch (_) {
    $("#health-badge").textContent = "服务异常";
    $("#health-badge").className = "badge badge-danger";
  }
}

async function loadProjects() {
  state.projects = await api("/api/projects");
  renderProjectList();
  if (!state.currentProjectId && state.projects.length > 0) {
    selectProject(state.projects[0].id);
  } else if (state.projects.length === 0) {
    state.currentProjectId = null;
    $("#empty-state").classList.remove("hidden");
    $("#workspace").classList.add("hidden");
  }
}

function renderProjectList() {
  const container = $("#project-list");
  if (state.projects.length === 0) {
    container.innerHTML = '<p class="muted small">暂无项目，请点击上方“+ 新建”</p>';
    return;
  }
  container.innerHTML = state.projects
    .map(
      (p) => `
      <div class="project-item ${p.id === state.currentProjectId ? "active" : ""}" data-id="${escapeHtml(p.id)}">
        <div class="name">${escapeHtml(p.name)}</div>
        <div class="meta">${escapeHtml(p.id)} · ${escapeHtml(p.tech_stack)}</div>
      </div>`
    )
    .join("");
  $$(".project-item").forEach((el) => {
    el.addEventListener("click", () => selectProject(el.dataset.id));
  });
}

async function selectProject(projectId) {
  state.currentProjectId = projectId;
  state.selectedSuiteId = null;
  renderProjectList();
  const proj = state.projects.find((p) => p.id === projectId);
  if (!proj) return;
  $("#empty-state").classList.add("hidden");
  $("#workspace").classList.remove("hidden");
  $("#current-project-name").textContent = proj.name;
  $("#current-project-desc").textContent = proj.description || "暂无项目描述";
  $("#current-project-id").textContent = proj.id;
  $("#current-project-stack").textContent = proj.tech_stack;
  $("#current-project-model").textContent = proj.ai_model;
  await refreshCurrentTab();
}

async function refreshCurrentTab() {
  if (!state.currentProjectId) return;
  if (state.activeTab === "dashboard") await loadDashboard();
  if (state.activeTab === "requirements") await loadRequirements();
  if (state.activeTab === "testpoints") await loadTestPoints();
  if (state.activeTab === "testcases") await loadTestCases();
  if (state.activeTab === "quality") await loadQuality();
  if (state.activeTab === "suites") await loadSuites();
  if (state.activeTab === "executions") await loadExecutions();
  if (state.activeTab === "repairs") await loadRepairs();
  if (state.activeTab === "mutation") await loadMutations();
  if (state.activeTab === "android") await loadAndroidWorkspace();
  if (state.activeTab === "reports") await loadReportCenter();
}

function switchTab(tabName) {
  state.activeTab = tabName;
  $$(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tabName));
  $$(".tab-panel").forEach((panel) => panel.classList.toggle("active", panel.id === `tab-${tabName}`));
  refreshCurrentTab();
}

async function loadDashboard() {
  const pid = state.currentProjectId;
  const [dash, history] = await Promise.all([
    api(`/api/projects/${pid}/dashboard`),
    api(`/api/projects/${pid}/history?limit=15`),
  ]);

  const passRateText = dash.latest_pass_rate !== null ? `${dash.latest_pass_rate}%` : "未执行";
  const mutScoreText = dash.latest_mutation_score !== null ? `${dash.latest_mutation_score}%` : "未运行";
  $("#kpi-grid").innerHTML = [
    { label: "结构化需求", value: `${dash.requirement_count} (已确认 ${dash.confirmed_requirement_count})` },
    { label: "测试点 / 用例", value: `${dash.test_point_count} / ${dash.test_case_count}` },
    { label: "需求覆盖率", value: `${dash.coverage.requirement_coverage_rate}%` },
    { label: "质量平均分", value: `${dash.quality.average_score} (${dash.quality.overall_risk_level})` },
    { label: "最近通过率 / AI 修复", value: `${passRateText} / ${dash.repair_count}` },
    { label: "Mutation Score (任务数)", value: `${mutScoreText} (${dash.mutation_task_count})` },
  ]
    .map(
      (k) => `<div class="kpi-card"><div class="kpi-label">${escapeHtml(k.label)}</div><div class="kpi-value">${escapeHtml(k.value)}</div></div>`
    )
    .join("");

  $("#coverage-note").textContent = dash.coverage.note;
  const rows = dash.coverage.traceability;
  $("#traceability-tbody").innerHTML = rows.length
    ? rows
        .map(
          (r) => `
      <tr>
        <td><code>${escapeHtml(r.requirement_id)}</code></td>
        <td>${escapeHtml(r.requirement_title)}</td>
        <td>${escapeHtml(r.module)}</td>
        <td><span class="tag">${escapeHtml(r.priority)}</span></td>
        <td>${r.test_point_count}</td>
        <td>${r.test_case_count} (${r.approved_case_count})</td>
        <td><span class="badge ${r.covered ? "badge-ok" : "badge-warn"}">${r.covered ? "已覆盖" : "未覆盖"}</span></td>
      </tr>`
        )
        .join("")
    : '<tr><td colspan="7" class="muted">暂无需求数据，请先前往“需求解析”上传或粘贴需求。</td></tr>';

  $("#history-list").innerHTML = history.length
    ? history
        .map(
          (h) => `<li><strong>${escapeHtml(h.action)}</strong> · ${escapeHtml(h.detail)} <span class="muted small">(${new Date(h.created_at).toLocaleString()})</span></li>`
        )
        .join("")
    : '<li class="muted">暂无操作记录</li>';
}

async function loadRequirements() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/requirements`);
  const container = $("#requirements-list");
  if (!items.length) {
    container.innerHTML = '<p class="muted">尚未解析任何需求，请在上方上传文档或粘贴文本。</p>';
    return;
  }
  container.innerHTML = items
    .map(
      (r) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(r.requirement_id)} · ${escapeHtml(r.title)}</div>
            <div class="meta-row">
              <span class="tag">${escapeHtml(r.module)}</span>
              <span class="tag">${escapeHtml(r.priority)}</span>
              <span class="badge ${r.status === "confirmed" ? "badge-ok" : "badge-warn"}">${r.status === "confirmed" ? "已确认" : "草稿"}</span>
              <span class="muted small">来源: ${escapeHtml(r.source_file)} (${escapeHtml(r.source_location)}) · v${r.version}</span>
            </div>
          </div>
          <div class="btn-group">
            ${
              r.status !== "confirmed"
                ? `<button class="btn btn-secondary btn-sm" onclick="confirmRequirement('${r.requirement_id}')">确认需求</button>`
                : ""
            }
            <button class="btn btn-danger btn-sm" onclick="deleteRequirement('${r.requirement_id}')">删除</button>
          </div>
        </div>
        <div class="item-body">
          <p>${escapeHtml(r.description)}</p>
          ${r.business_rules.length ? `<strong>业务规则：</strong><ul>${r.business_rules.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : ""}
          ${r.constraints.length ? `<strong>业务约束：</strong><ul>${r.constraints.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : ""}
          ${
            r.ambiguities.length
              ? `<div class="ambiguity-box"><strong>歧义提示：</strong>${r.ambiguities.map((x) => escapeHtml(x)).join("；")}</div>`
              : ""
          }
        </div>
      </div>`
    )
    .join("");
}

window.confirmRequirement = async (reqId) => {
  await api(`/api/projects/${state.currentProjectId}/requirements/${reqId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: "confirmed", change_note: "人工确认需求" }),
  });
  showToast("需求已确认");
  await loadRequirements();
};

window.deleteRequirement = async (reqId) => {
  if (!confirm(`确定删除需求 ${reqId} 及其关联测试点/用例？`)) return;
  await api(`/api/projects/${state.currentProjectId}/requirements/${reqId}`, { method: "DELETE" });
  showToast("需求已删除");
  await loadRequirements();
};

async function loadTestPoints() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/test-points`);
  $("#testpoints-tbody").innerHTML = items.length
    ? items
        .map(
          (tp) => `
      <tr>
        <td><code>${escapeHtml(tp.test_point_id)}</code></td>
        <td><code>${escapeHtml(tp.requirement_id)}</code></td>
        <td><strong>${escapeHtml(tp.title)}</strong><div class="muted small">${escapeHtml(tp.description)}</div></td>
        <td><span class="tag">${escapeHtml(tp.dimension)}</span></td>
        <td>${escapeHtml(tp.design_method)}</td>
        <td><span class="tag">${escapeHtml(tp.priority)}</span></td>
      </tr>`
        )
        .join("")
    : '<tr><td colspan="6" class="muted">暂无测试点，请点击“生成测试点”。</td></tr>';
}

async function loadTestCases() {
  const pid = state.currentProjectId;
  const params = new URLSearchParams();
  if ($("#filter-priority").value) params.set("priority", $("#filter-priority").value);
  if ($("#filter-type").value) params.set("case_type", $("#filter-type").value);
  if ($("#filter-status").value) params.set("review_status", $("#filter-status").value);
  const query = params.toString() ? `?${params.toString()}` : "";
  const items = await api(`/api/projects/${pid}/test-cases${query}`);
  const container = $("#testcases-list");
  if (!items.length) {
    container.innerHTML = '<p class="muted">暂无符合条件的测试用例，请点击“AI 生成用例”。</p>';
    return;
  }
  container.innerHTML = items
    .map(
      (tc) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(tc.case_id)} · ${escapeHtml(tc.title)}</div>
            <div class="meta-row">
              <span class="tag">${escapeHtml(tc.module)}</span>
              <span class="tag">${escapeHtml(tc.case_type)}</span>
              <span class="tag">${escapeHtml(tc.priority)}</span>
              <span class="badge ${tc.review_status === "Approved" ? "badge-ok" : tc.review_status === "Rejected" ? "badge-danger" : "badge-warn"}">${escapeHtml(tc.review_status)}</span>
              <span class="muted small">需求: ${escapeHtml(tc.requirement_id)} · 测试点: ${escapeHtml(tc.test_point_id || "-")} · v${tc.version}</span>
            </div>
          </div>
          <div class="btn-group">
            <select class="status-select" onchange="updateCaseStatus('${tc.case_id}', this.value)">
              ${["Draft", "Pending Review", "Approved", "Rejected", "Archived"]
                .map((s) => `<option value="${s}" ${tc.review_status === s ? "selected" : ""}>${s}</option>`)
                .join("")}
            </select>
            <button class="btn btn-ghost btn-sm" onclick="regenerateCase('${tc.case_id}')">重新生成</button>
            <button class="btn btn-ghost btn-sm" onclick="duplicateCase('${tc.case_id}')">复制</button>
            <button class="btn btn-danger btn-sm" onclick="deleteCase('${tc.case_id}')">删除</button>
          </div>
        </div>
        <div class="item-body">
          <div><strong>前置条件：</strong>${escapeHtml(tc.preconditions.join("；") || "无")}</div>
          <div><strong>测试数据：</strong><code>${escapeHtml(JSON.stringify(tc.test_data))}</code></div>
          <div><strong>测试步骤：</strong><ol>${tc.steps.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ol></div>
          <div><strong>预期结果：</strong>${escapeHtml(tc.expected_result)}</div>
        </div>
      </div>`
    )
    .join("");
}

window.updateCaseStatus = async (caseId, status) => {
  await api(`/api/projects/${state.currentProjectId}/test-cases/${caseId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ review_status: status, change_note: `状态流转至 ${status}` }),
  });
  showToast(`用例 ${caseId} 状态已更新为 ${status}`);
  await loadTestCases();
};

window.regenerateCase = async (caseId) => {
  await api(`/api/projects/${state.currentProjectId}/test-cases/${caseId}/regenerate`, { method: "POST" });
  showToast(`用例 ${caseId} 已重新生成`);
  await loadTestCases();
};

window.duplicateCase = async (caseId) => {
  await api(`/api/projects/${state.currentProjectId}/test-cases/${caseId}/duplicate`, { method: "POST" });
  showToast(`已复制用例 ${caseId}`);
  await loadTestCases();
};

window.deleteCase = async (caseId) => {
  if (!confirm(`确定删除测试用例 ${caseId}？`)) return;
  await api(`/api/projects/${state.currentProjectId}/test-cases/${caseId}`, { method: "DELETE" });
  showToast("测试用例已删除");
  await loadTestCases();
};

async function loadQuality() {
  const pid = state.currentProjectId;
  const report = await api(`/api/projects/${pid}/quality`);
  $("#quality-summary").innerHTML = [
    { label: "评估用例总数", value: report.total_cases },
    { label: "质量平均分", value: report.average_score },
    { label: "整体风险等级", value: report.overall_risk_level },
    { label: "发现问题数", value: report.issue_count },
  ]
    .map((k) => `<div class="kpi-card"><div class="kpi-label">${escapeHtml(k.label)}</div><div class="kpi-value">${escapeHtml(k.value)}</div></div>`)
    .join("");

  $("#quality-recommendations").innerHTML = report.recommendations.map((r) => `<div>• ${escapeHtml(r)}</div>`).join("");
  $("#quality-issues-tbody").innerHTML = report.issues.length
    ? report.issues
        .map(
          (i) => `
      <tr>
        <td><code>${escapeHtml(i.case_id)}</code></td>
        <td>${escapeHtml(i.check_item)}</td>
        <td><span class="badge ${i.severity === "High" ? "badge-danger" : i.severity === "Medium" ? "badge-warn" : "badge-ok"}">${escapeHtml(i.severity)}</span></td>
        <td>${escapeHtml(i.message)}</td>
        <td>${escapeHtml(i.suggestion)}</td>
      </tr>`
        )
        .join("")
    : '<tr><td colspan="5" class="muted">未发现静态质量问题。</td></tr>';
}

/* ==================== v0.7.0 Suites ==================== */
async function loadSuites() {
  const pid = state.currentProjectId;
  state.suites = await api(`/api/projects/${pid}/suites`);
  const container = $("#suites-list");
  if (!state.suites.length) {
    container.innerHTML = '<p class="muted">暂无持久化自动化套件，请先在“测试用例”审核通过至少一条用例后点击上方“生成并保存套件”。</p>';
    $("#suite-editor-card").classList.add("hidden");
    return;
  }
  container.innerHTML = state.suites
    .map(
      (s) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(s.suite_id)} · ${escapeHtml(s.name)} <span class="muted small">v${s.version}</span></div>
            <div class="meta-row">
              <span class="badge ${s.review_status === "Approved" ? "badge-ok" : "badge-warn"}">${escapeHtml(s.review_status)}</span>
              <span class="badge ${s.syntax_valid ? "badge-ok" : "badge-danger"}">语法: ${s.syntax_valid ? "通过" : "失败"}</span>
              <span class="badge ${s.static_passed ? "badge-ok" : "badge-danger"}">静态: ${s.static_passed ? "通过" : "失败"}</span>
              <span class="badge ${s.security_passed ? "badge-ok" : "badge-danger"}">安全: ${s.security_passed ? "通过" : "失败"}</span>
              <span class="muted small">关联用例: ${s.case_ids.length} 条</span>
            </div>
          </div>
          <div class="btn-group">
            <button class="btn btn-ghost btn-sm" onclick="openSuiteEditor('${s.suite_id}')">查看/编辑代码</button>
            ${
              s.review_status !== "Approved"
                ? `<button class="btn btn-secondary btn-sm" onclick="approveSuite('${s.suite_id}')">审核通过</button>`
                : `<button class="btn btn-primary btn-sm" onclick="runSuiteQuick('${s.suite_id}')">▶ 执行</button>`
            }
            <button class="btn btn-danger btn-sm" onclick="deleteSuite('${s.suite_id}')">删除</button>
          </div>
        </div>
      </div>`
    )
    .join("");

  if (state.selectedSuiteId && state.suites.some((s) => s.suite_id === state.selectedSuiteId)) {
    openSuiteEditor(state.selectedSuiteId);
  }
}

window.openSuiteEditor = (suiteId) => {
  const s = state.suites.find((x) => x.suite_id === suiteId);
  if (!s) return;
  state.selectedSuiteId = suiteId;
  $("#suite-editor-card").classList.remove("hidden");
  $("#editor-suite-title").textContent = `${s.suite_id} · ${s.name} (v${s.version})`;
  $("#suite-code-editor").value = s.code;
  const findings = [...(s.static_findings || []), ...(s.security_findings || [])];
  $("#codegen-meta").innerHTML = `
    <span class="badge ${s.review_status === "Approved" ? "badge-ok" : "badge-warn"}">审核状态: ${escapeHtml(s.review_status)}</span>
    <span class="badge ${s.syntax_valid ? "badge-ok" : "badge-danger"}">语法: ${s.syntax_valid ? "通过" : "失败"}</span>
    <span class="badge ${s.static_passed ? "badge-ok" : "badge-danger"}">静态: ${s.static_passed ? "通过" : "失败"}</span>
    <span class="badge ${s.security_passed ? "badge-ok" : "badge-danger"}">安全: ${s.security_passed ? "通过" : "失败"}</span>
    ${findings.length ? `<span class="badge badge-danger">${escapeHtml(findings.join("；"))}</span>` : ""}
  `;
};

window.approveSuite = async (suiteId) => {
  try {
    await api(`/api/projects/${state.currentProjectId}/suites/${suiteId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ review_status: "Approved", change_note: "人工审核通过自动化脚本" }),
    });
    showToast(`套件 ${suiteId} 已审核通过，可执行`);
    await loadSuites();
  } catch (err) {
    showToast(err.message);
  }
};

window.deleteSuite = async (suiteId) => {
  if (!confirm(`确定删除测试套件 ${suiteId} 及关联执行记录？`)) return;
  await api(`/api/projects/${state.currentProjectId}/suites/${suiteId}`, { method: "DELETE" });
  if (state.selectedSuiteId === suiteId) state.selectedSuiteId = null;
  showToast("测试套件已删除");
  await loadSuites();
};

window.runSuiteQuick = async (suiteId) => {
  try {
    const exec = await api(`/api/projects/${state.currentProjectId}/suites/${suiteId}/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scope: "all" }),
    });
    showToast(`执行完成：${exec.status} (${exec.passed_count}/${exec.total_count})`);
    switchTab("executions");
  } catch (err) {
    showToast(err.message);
  }
};

async function generateCode() {
  const pid = state.currentProjectId;
  const onlyApproved = $("#codegen-only-approved").checked;
  const codegenMode = $("#codegen-mode-select").value;
  const suiteName = $("#suite-name-input").value.trim();
  const targetBaseUrl = $("#suite-base-url-input").value.trim();
  const apiSpec = $("#suite-api-spec").value.trim();
  const targetModuleName = $("#suite-target-module").value.trim() || "target_module";
  const targetSourceCode = $("#suite-target-source").value;
  if (codegenMode === "unit_source" && !targetSourceCode.trim()) {
    setFeedback("#codegen-status", "warn", "请先粘贴真实被测 Python 业务代码（或点击「载入示例真实业务代码」）。");
    return;
  }
  const btn = $("#btn-generate-code");
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "正在生成代码...";
  setFeedback("#codegen-status", "info", "正在调用 AI 生成真实可执行 pytest 测试代码（禁用假 Mock），请稍候...");
  try {
    const res = await api(`/api/projects/${pid}/codegen/pytest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        only_approved: onlyApproved,
        suite_name: suiteName,
        codegen_mode: codegenMode,
        target_base_url: targetBaseUrl,
        api_spec: apiSpec,
        target_module_name: targetModuleName,
        target_source_code: targetSourceCode,
        save_suite: true,
      }),
    });
    $("#suite-name-input").value = "";
    state.selectedSuiteId = res.suite_id;
    const msg = res.fallback_reason
      ? `已生成[${res.codegen_mode}]套件 ${res.suite_id}（引擎：${res.provider_used}；降级原因：${res.fallback_reason}）`
      : `已生成[${res.codegen_mode}]套件 ${res.suite_id}（共 ${res.generated_case_ids.length} 条用例，引擎：${res.provider_used}）`;
    setFeedback("#codegen-status", res.fallback_reason ? "warn" : "ok", msg);
    showToast(msg);
    await loadSuites();
  } catch (err) {
    setFeedback("#codegen-status", "error", `生成失败：${err.message}`);
    throw err;
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
}

/* ==================== v0.8.0 Executions & AI Analysis ==================== */
function statusBadgeClass(st) {
  if (st === "Passed" || st === "修复成功") return "badge-ok";
  if (st === "Skipped" || st === "需要人工确认") return "badge-warn";
  return "badge-danger";
}

async function loadExecutions() {
  const pid = state.currentProjectId;
  const [suites, executions] = await Promise.all([
    api(`/api/projects/${pid}/suites`),
    api(`/api/projects/${pid}/executions`),
  ]);
  state.suites = suites;
  const selectEl = $("#exec-suite-select");
  selectEl.innerHTML = suites.length
    ? suites.map((s) => `<option value="${s.suite_id}">${escapeHtml(s.suite_id)} · ${escapeHtml(s.name)} (${s.review_status})</option>`).join("")
    : '<option value="">请先生成并审核套件</option>';

  const container = $("#executions-list");
  if (!executions.length) {
    container.innerHTML = '<p class="muted">暂无测试执行记录，请选择已审核通过的套件点击“执行测试”。</p>';
    return;
  }
  container.innerHTML = executions
    .map(
      (ex) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(ex.execution_id)} · 套件 ${escapeHtml(ex.suite_id)}</div>
            <div class="meta-row">
              <span class="badge ${statusBadgeClass(ex.status)}">${escapeHtml(ex.status)}</span>
              <span class="tag">范围: ${escapeHtml(ex.scope)} (${escapeHtml(ex.scope_filter || "all")})</span>
              <span class="tag">通过 ${ex.passed_count} / 失败 ${ex.failed_count} / 错误 ${ex.error_count} / 跳过 ${ex.skipped_count}</span>
              <span class="muted small">耗时 ${ex.duration_ms} ms · ${new Date(ex.created_at).toLocaleString()}</span>
            </div>
          </div>
          <div class="btn-group">
            ${
              ex.failed_count + ex.error_count > 0 || ex.status === "Timeout"
                ? `
                  <button class="btn btn-secondary btn-sm" onclick="analyzeExecution('${ex.execution_id}')">AI 失败分析</button>
                  <button class="btn btn-ghost btn-sm" onclick="proposeRepair('${ex.execution_id}', false)">生成修复建议</button>
                  <button class="btn btn-primary btn-sm" onclick="proposeRepair('${ex.execution_id}', true)">受控自动修复并重跑</button>
                `
                : ""
            }
          </div>
        </div>
        <div class="table-wrap" style="margin-top:10px;">
          <table>
            <thead>
              <tr>
                <th>状态</th>
                <th>用例节点与反向追溯链</th>
                <th>耗时</th>
                <th>失败断言 / 异常</th>
              </tr>
            </thead>
            <tbody>
              ${ex.items
                .map(
                  (it) => `
                <tr>
                  <td><span class="badge ${statusBadgeClass(it.status)}">${escapeHtml(it.status)}</span></td>
                  <td>
                    <div><code>${escapeHtml(it.node_id)}</code></div>
                    ${
                      it.trace
                        ? `<div class="trace-chain">追溯：${escapeHtml(it.trace.suite_id)} → ${escapeHtml(it.trace.case_id || "-")} → ${escapeHtml(it.trace.test_point_id || "-")} → ${escapeHtml(it.trace.requirement_id || "-")} ${escapeHtml(it.trace.requirement_title || "")}</div>`
                        : ""
                    }
                  </td>
                  <td>${it.duration_ms} ms</td>
                  <td>
                    ${it.failure_assertion ? `<div><code>${escapeHtml(it.failure_assertion)}</code></div>` : ""}
                    ${it.error_message ? `<div class="muted small">${escapeHtml(it.error_message)}</div>` : '<span class="muted">-</span>'}
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>`
    )
    .join("");
}

window.analyzeExecution = async (executionId) => {
  try {
    const report = await api(`/api/projects/${state.currentProjectId}/executions/${executionId}/analyze`, {
      method: "POST",
    });
    $("#analysis-card").classList.remove("hidden");
    $("#analysis-title").textContent = `AI 失败原因分析 · ${executionId} (${report.provider_used})`;
    $("#analysis-content").innerHTML = `
      <div class="notice">${escapeHtml(report.summary)}</div>
      ${report.analyses
        .map(
          (a) => `
        <div class="item-card" style="margin-bottom:8px;">
          <div class="item-title">${escapeHtml(a.case_id || a.node_id)} <span class="muted small">需求: ${escapeHtml(a.requirement_id || "-")}</span></div>
          <div class="item-body">
            <div><strong>失败断言：</strong><code>${escapeHtml(a.failure_assertion || "-")}</code></div>
            <div><strong>根因分析：</strong>${escapeHtml(a.root_cause)}</div>
            <div><strong>业务影响：</strong>${escapeHtml(a.business_impact)}</div>
            <div><strong>修复建议：</strong>${escapeHtml(a.suggestion)}</div>
          </div>
        </div>`
        )
        .join("")}
    `;
  } catch (err) {
    showToast(err.message);
  }
};

window.proposeRepair = async (executionId, autoApply) => {
  try {
    const rec = await api(`/api/projects/${state.currentProjectId}/executions/${executionId}/repair`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_apply: autoApply }),
    });
    showToast(`修复评估完成：${rec.repair_id} -> ${rec.status}`);
    switchTab("repairs");
  } catch (err) {
    showToast(err.message);
  }
};

/* ==================== v0.8.0 Controlled AI Repairs ==================== */
async function loadRepairs() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/repairs`);
  const container = $("#repairs-list");
  if (!items.length) {
    container.innerHTML = '<p class="muted">暂无 AI 修复记录。当测试执行出现失败时，可在“测试执行”页触发失败分析与受控修复。</p>';
    return;
  }
  container.innerHTML = items
    .map(
      (r) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(r.repair_id)} · 套件 ${escapeHtml(r.suite_id)} (来源执行: ${escapeHtml(r.execution_id)})</div>
            <div class="meta-row">
              <span class="badge ${statusBadgeClass(r.status)}">${escapeHtml(r.status)}</span>
              <span class="badge ${r.guard_passed ? "badge-ok" : "badge-danger"}">AST 安全守卫: ${r.guard_passed ? "通过" : "拦截"}</span>
              <span class="tag">引擎: ${escapeHtml(r.provider_used)}</span>
              ${r.rerun_execution_id ? `<span class="tag">重跑记录: ${escapeHtml(r.rerun_execution_id)}</span>` : ""}
            </div>
          </div>
          <div class="btn-group">
            ${
              !r.applied && r.guard_passed
                ? `<button class="btn btn-primary btn-sm" onclick="applyRepair('${r.repair_id}')">人工确认并应用修复（自动重跑）</button>`
                : ""
            }
          </div>
        </div>
        <div class="item-body">
          <div><strong>修复原因：</strong>${escapeHtml(r.reason)}</div>
          <div><strong>业务影响：</strong>${escapeHtml(r.business_impact)}</div>
          <div><strong>建议：</strong>${escapeHtml(r.suggestion)}</div>
          ${
            r.guard_findings.length
              ? `<div class="ambiguity-box"><strong>安全守卫拦截明细：</strong>${r.guard_findings.map((x) => escapeHtml(x)).join("；")}</div>`
              : ""
          }
          ${
            r.diff_text
              ? `<div style="margin-top:8px;"><strong>修复前后代码 Diff：</strong><pre class="diff-block">${escapeHtml(r.diff_text)}</pre></div>`
              : ""
          }
        </div>
      </div>`
    )
    .join("");
}

window.applyRepair = async (repairId) => {
  try {
    const rec = await api(`/api/projects/${state.currentProjectId}/repairs/${repairId}/apply`, {
      method: "POST",
    });
    showToast(`已应用修复并重跑测试 -> ${rec.status}`);
    await loadRepairs();
  } catch (err) {
    showToast(err.message);
  }
};

function bindEvents() {
  $$(".tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  const openModal = () => $("#project-modal").classList.remove("hidden");
  const closeModal = () => $("#project-modal").classList.add("hidden");
  $("#btn-new-project").addEventListener("click", openModal);
  $("#btn-empty-create").addEventListener("click", openModal);
  $("#btn-cancel-modal").addEventListener("click", closeModal);

  $("#create-project-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const created = await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: $("#proj-name").value,
          description: $("#proj-desc").value,
          tech_stack: $("#proj-stack").value,
        }),
      });
      $("#create-project-form").reset();
      closeModal();
      showToast(`已创建项目：${created.name}`);
      await loadProjects();
      await selectProject(created.id);
    } catch (err) {
      showToast(err.message);
    }
  });

  $("#btn-refresh").addEventListener("click", refreshCurrentTab);
  $("#btn-delete-project").addEventListener("click", async () => {
    if (!confirm("确定删除当前项目及所有关联数据？此操作不可恢复。")) return;
    await api(`/api/projects/${state.currentProjectId}`, { method: "DELETE" });
    state.currentProjectId = null;
    showToast("项目已删除");
    await loadProjects();
  });

  $("#upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("#req-file-input").files[0];
    if (!file) {
      setFeedback("#upload-status", "warn", "请先点击上方选择需要上传的需求文档（.pdf/.docx/.xlsx/.csv/.txt/.md）。");
      showToast("请先选择需求文档");
      return;
    }
    const btn = $("#btn-upload-parse");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "正在解析文档...";
    setFeedback("#upload-status", "info", `正在解析文件 ${file.name}，请稍候...`);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const res = await api(`/api/projects/${state.currentProjectId}/requirements/parse-file`, {
        method: "POST",
        body: formData,
      });
      $("#upload-form").reset();
      const msg = `成功从 ${res.source_file} 提取 ${res.requirements.length} 条需求（解析引擎：${res.provider_used}）`;
      setFeedback("#upload-status", "ok", msg);
      showToast(msg);
      await loadRequirements();
    } catch (err) {
      setFeedback("#upload-status", "error", `解析失败：${err.message}`);
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });

  $("#paste-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const content = $("#paste-content").value.trim();
    if (!content) {
      const selectedFile = $("#req-file-input").files[0];
      const hint = selectedFile
        ? `文本输入框为空；检测到你在左侧已选择了文件「${selectedFile.name}」，请点击左侧的「上传并解析该文档」按钮。`
        : "请先在上方文本框中粘贴需求内容，再点击解析。";
      setFeedback("#paste-status", "warn", hint);
      showToast(hint);
      return;
    }
    const btn = $("#btn-paste-parse");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "正在解析文本...";
    setFeedback("#paste-status", "info", "正在解析文本需求，请稍候...");
    try {
      const res = await api(`/api/projects/${state.currentProjectId}/requirements/parse-text`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_name: $("#paste-source-name").value || "manual_requirement.md",
          content,
        }),
      });
      const msg = `成功从文本提取 ${res.requirements.length} 条需求（解析引擎：${res.provider_used}）`;
      setFeedback("#paste-status", "ok", msg);
      showToast(msg);
      await loadRequirements();
    } catch (err) {
      setFeedback("#paste-status", "error", `解析失败：${err.message}`);
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });

  const handleGenTP = async () => {
    try {
      const items = await api(`/api/projects/${state.currentProjectId}/test-points/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      showToast(`新增 ${items.length} 个测试点`);
      switchTab("testpoints");
    } catch (err) {
      showToast(err.message);
    }
  };
  $("#btn-gen-tp-from-req").addEventListener("click", handleGenTP);
  $("#btn-generate-tp").addEventListener("click", handleGenTP);

  const handleGenTC = async () => {
    try {
      const items = await api(`/api/projects/${state.currentProjectId}/test-cases/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      showToast(`新增 ${items.length} 条结构化测试用例`);
      switchTab("testcases");
    } catch (err) {
      showToast(err.message);
    }
  };
  $("#btn-gen-tc-from-tp").addEventListener("click", handleGenTC);
  $("#btn-generate-tc").addEventListener("click", handleGenTC);

  $("#btn-apply-filter").addEventListener("click", loadTestCases);
  $("#btn-export-json").addEventListener("click", () => {
    window.location.href = `/api/projects/${state.currentProjectId}/test-cases/export?fmt=json`;
  });
  $("#btn-export-csv").addEventListener("click", () => {
    window.location.href = `/api/projects/${state.currentProjectId}/test-cases/export?fmt=csv`;
  });
  $("#btn-export-xlsx").addEventListener("click", () => {
    window.location.href = `/api/projects/${state.currentProjectId}/test-cases/export?fmt=xlsx`;
  });

  $("#btn-run-quality").addEventListener("click", loadQuality);
  $("#codegen-mode-select").addEventListener("change", (e) => {
    const isUnit = e.target.value === "unit_source";
    $("#mode-unit-source-box").classList.toggle("hidden", !isUnit);
    $("#mode-api-real-box").classList.toggle("hidden", isUnit);
  });
  $("#btn-load-suite-sample-src").addEventListener("click", async () => {
    const sample = await api("/api/mutation/sample");
    $("#suite-target-module").value = sample.target_module_name;
    $("#suite-target-source").value = sample.target_code;
    setFeedback("#codegen-status", "info", "已载入真实业务模块（validate_coupon_template），可直接点击「生成并保存套件」。");
  });
  $("#btn-generate-code").addEventListener("click", async () => {
    try {
      await generateCode();
    } catch (err) {
      showToast(err.message);
    }
  });
  $("#btn-copy-code").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#suite-code-editor").value);
    showToast("代码已复制到剪贴板");
  });
  $("#btn-save-suite-code").addEventListener("click", async () => {
    if (!state.selectedSuiteId) return;
    try {
      await api(`/api/projects/${state.currentProjectId}/suites/${state.selectedSuiteId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: $("#suite-code-editor").value,
          change_note: "Web 编辑器修改测试代码",
        }),
      });
      showToast("代码已保存并完成语法/静态/安全检查（需重新审核后执行）");
      await loadSuites();
    } catch (err) {
      showToast(err.message);
    }
  });
  $("#btn-approve-suite").addEventListener("click", () => {
    if (state.selectedSuiteId) approveSuite(state.selectedSuiteId);
  });
  $("#btn-run-suite-all").addEventListener("click", () => {
    if (state.selectedSuiteId) runSuiteQuick(state.selectedSuiteId);
  });

  $("#btn-trigger-exec").addEventListener("click", async () => {
    const suiteId = $("#exec-suite-select").value;
    if (!suiteId) {
      showToast("请先生成并审核测试套件");
      return;
    }
    const scope = $("#exec-scope-select").value;
    const filterVal = $("#exec-filter-input").value.trim();
    const overrideUrl = $("#exec-base-url-input").value.trim();
    const payload = { scope };
    if (scope === "single" && filterVal) payload.case_ids = [filterVal];
    if (scope === "module" && filterVal) payload.module = filterVal;
    if (scope === "tag" && filterVal) payload.tag = filterVal;
    if (overrideUrl) payload.target_base_url = overrideUrl;
    try {
      const exec = await api(`/api/projects/${state.currentProjectId}/suites/${suiteId}/execute`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showToast(`测试执行完成：${exec.status} (${exec.passed_count}/${exec.total_count})`);
      await loadExecutions();
    } catch (err) {
      showToast(err.message);
    }
  });
  $("#btn-close-analysis").addEventListener("click", () => $("#analysis-card").classList.add("hidden"));
  $("#btn-refresh-repairs").addEventListener("click", loadRepairs);

  // v0.9.0 Mutation Testing
  $("#btn-load-mut-sample").addEventListener("click", async () => {
    const sample = await api("/api/mutation/sample");
    $("#mut-name").value = sample.name;
    $("#mut-module").value = sample.target_module_name;
    $("#mut-target-code").value = sample.target_code;
    $("#mut-test-code").value = sample.test_code;
    setFeedback("#mutation-status", "info", "已载入优惠券校验示例模块与测试代码，可直接点击「▶ 运行变异测试」。");
  });
  $("#btn-run-mutation").addEventListener("click", runMutationTask);
  $("#btn-refresh-mutations").addEventListener("click", loadMutations);

  // v1.0.0 Report Center
  $("#btn-refresh-reports").addEventListener("click", loadReportCenter);
  $("#btn-export-report-md").addEventListener("click", () => {
    window.location.href = `/api/projects/${state.currentProjectId}/reports/export?fmt=md`;
  });
  $("#btn-export-report-json").addEventListener("click", () => {
    window.location.href = `/api/projects/${state.currentProjectId}/reports/export?fmt=json`;
  });

  // v1.0.0 Runtime LLM Config Modal
  $("#btn-open-config").addEventListener("click", openConfigModal);
  $("#btn-close-config").addEventListener("click", () => $("#config-modal").classList.add("hidden"));
  $("#config-form").addEventListener("submit", saveRuntimeConfig);
  $("#btn-test-llm").addEventListener("click", testLLMConnectivity);

  // v1.1.0 Android Automation
  $$("#android-subtabs .subtab").forEach((btn) => {
    btn.addEventListener("click", () => switchAndroidSubtab(btn.dataset.subtab));
  });
  $("#btn-android-check-env").addEventListener("click", loadAndroidEnvironment);
  $("#btn-android-refresh-all").addEventListener("click", loadAndroidWorkspace);
  $("#btn-android-discover").addEventListener("click", discoverAndroidDevices);
  $("#android-device-form").addEventListener("submit", registerAndroidDevice);
  $("#btn-and-load-sample-xml").addEventListener("click", loadSampleAndroidPageXml);
  $("#btn-and-analyze-page").addEventListener("click", analyzeAndroidPage);
  $("#btn-and-design-flow").addEventListener("click", designAndroidFlow);
  $("#btn-and-gen-script").addEventListener("click", generateAndroidScript);
  $("#btn-and-save-script").addEventListener("click", saveAndroidScript);
  $("#btn-and-approve-script").addEventListener("click", approveAndroidScript);
  $("#btn-and-run-script").addEventListener("click", executeSelectedAndroidScript);
  $("#btn-and-load-sample-log").addEventListener("click", loadSampleAndroidLogcat);
  $("#btn-and-analyze-log").addEventListener("click", analyzeAndroidLogcat);
  $("#btn-and-run-ai-diag").addEventListener("click", runAdhocAndroidFailureDiag);
}

/* ==================== v0.9.0 Mutation Testing ==================== */
function mutantBadgeClass(st) {
  if (st === "Killed") return "badge-ok";
  if (st === "Survived" || st === "Not Covered") return "badge-danger";
  return "badge-warn";
}

async function runMutationTask() {
  const pid = state.currentProjectId;
  const targetCode = $("#mut-target-code").value.trim();
  const testCode = $("#mut-test-code").value.trim();
  if (!targetCode || !testCode) {
    setFeedback("#mutation-status", "warn", "请先输入目标代码与测试代码（或点击「载入示例被测代码与测试」）。");
    return;
  }
  const btn = $("#btn-run-mutation");
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "变异测试运行中...";
  setFeedback("#mutation-status", "info", "正在执行基线行覆盖追踪并隔离运行 AST 变异体，请稍候...");
  try {
    const task = await api(`/api/projects/${pid}/mutations/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: $("#mut-name").value.trim() || "变异测试任务",
        target_module_name: $("#mut-module").value.trim() || "target_module",
        target_code: targetCode,
        test_code: testCode,
        max_mutants: Number($("#mut-max").value) || 20,
      }),
    });
    const msg = `变异测试完成 (${task.task_id})：Mutation Score = ${task.mutation_score}% (Killed ${task.killed_count} / Survived ${task.survived_count} / Not Covered ${task.not_covered_count})`;
    setFeedback("#mutation-status", task.survived_count > 0 ? "warn" : "ok", msg);
    showToast(msg);
    await loadMutations();
  } catch (err) {
    setFeedback("#mutation-status", "error", `运行失败：${err.message}`);
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

async function loadMutations() {
  const pid = state.currentProjectId;
  const tasks = await api(`/api/projects/${pid}/mutations`);
  const container = $("#mutations-list");
  if (!tasks.length) {
    container.innerHTML = '<p class="muted">暂无变异测试记录，可点击上方「载入示例被测代码与测试」后立即运行体验。</p>';
    return;
  }
  container.innerHTML = tasks
    .map(
      (t) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(t.task_id)} · ${escapeHtml(t.name)}</div>
            <div class="meta-row">
              <span class="badge ${t.mutation_score >= 80 ? "badge-ok" : t.mutation_score >= 50 ? "badge-warn" : "badge-danger"}">Mutation Score: ${t.mutation_score}%</span>
              <span class="tag">有效变异 ${t.valid_mutants} / 总计 ${t.total_mutants}</span>
              <span class="badge badge-ok">Killed: ${t.killed_count}</span>
              <span class="badge badge-danger">Survived: ${t.survived_count}</span>
              <span class="badge badge-warn">Not Covered: ${t.not_covered_count}</span>
              <span class="muted small">排除(Err/TO/Inv): ${t.error_count}/${t.timeout_count}/${t.invalid_count}</span>
            </div>
          </div>
          <span class="muted small">${new Date(t.created_at).toLocaleString()}</span>
        </div>
        <div class="notice" style="margin-top:10px;">
          ${t.recommendations.map((r) => `<div>• ${escapeHtml(r)}</div>`).join("")}
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>状态</th>
                <th>算子 / 行号</th>
                <th>变异变更</th>
                <th>击杀用例 / 改进建议</th>
              </tr>
            </thead>
            <tbody>
              ${t.mutants
                .map(
                  (m) => `
                <tr>
                  <td><span class="badge ${mutantBadgeClass(m.status)}">${escapeHtml(m.status)}</span></td>
                  <td><div>${escapeHtml(m.operator)}</div><div class="muted small">Line ${m.lineno}</div></td>
                  <td><code>${escapeHtml(m.original_snippet)}</code> → <code>${escapeHtml(m.mutated_snippet)}</code></td>
                  <td>
                    ${m.killed_by.length ? `<div class="muted small">击杀: ${escapeHtml(m.killed_by.join(", "))}</div>` : ""}
                    ${m.suggestion ? `<div>${escapeHtml(m.suggestion)}</div>` : ""}
                    ${m.exclude_reason ? `<div class="muted small">排除原因: ${escapeHtml(m.exclude_reason)}</div>` : ""}
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>`
    )
    .join("");
}

/* ==================== v1.0.0 Report Center ==================== */
function renderTrendBars(points, emptyText) {
  if (!points || !points.length) return `<p class="muted small">${escapeHtml(emptyText)}</p>`;
  return `<div class="trend-list">${points
    .map((p) => {
      const cls = p.value >= 80 ? "ok" : p.value >= 50 ? "warn" : "danger";
      return `
        <div class="trend-row">
          <span class="muted">${escapeHtml(p.label)}</span>
          <div class="trend-bar-bg"><div class="trend-bar-fill ${cls}" style="width:${Math.max(2, Math.min(100, p.value))}%"></div></div>
          <strong>${p.value}% <span class="muted small">${escapeHtml(p.extra)}</span></strong>
        </div>`;
    })
    .join("")}</div>`;
}

async function loadReportCenter() {
  const pid = state.currentProjectId;
  const r = await api(`/api/projects/${pid}/reports/center`);
  const mutLatest = r.mutation_summary.latest_score !== null ? `${r.mutation_summary.latest_score}%` : "未运行";
  $("#report-center-content").innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">1. 需求分析</div><div class="kpi-value">${r.requirement_summary.total} 条</div><div class="muted small">已确认 ${r.requirement_summary.confirmed} · 歧义 ${r.requirement_summary.with_ambiguities}</div></div>
      <div class="kpi-card"><div class="kpi-label">2. 测试设计</div><div class="kpi-value">${r.test_design_summary.test_case_count} 用例</div><div class="muted small">${r.test_design_summary.test_point_count} 测试点</div></div>
      <div class="kpi-card"><div class="kpi-label">3. 用例质量</div><div class="kpi-value">${r.quality.average_score} 分</div><div class="muted small">风险: ${escapeHtml(r.quality.overall_risk_level)} · 问题 ${r.quality.issue_count}</div></div>
      <div class="kpi-card"><div class="kpi-label">4. 需求覆盖率</div><div class="kpi-value">${r.coverage.requirement_coverage_rate}%</div><div class="muted small">测试点覆盖 ${r.coverage.test_point_coverage_rate}%</div></div>
      <div class="kpi-card"><div class="kpi-label">5. 自动化执行</div><div class="kpi-value">${r.execution_summary.average_pass_rate}%</div><div class="muted small">共 ${r.execution_summary.total_executions} 次 · 修复成功率 ${r.repair_summary.success_rate}%</div></div>
      <div class="kpi-card"><div class="kpi-label">6. Mutation 有效性</div><div class="kpi-value">${mutLatest}</div><div class="muted small">任务 ${r.mutation_summary.total_tasks} · 存活 ${r.mutation_summary.total_survived}</div></div>
      ${
        r.android_summary
          ? `<div class="kpi-card"><div class="kpi-label">7. Android 自动化</div><div class="kpi-value">${r.android_summary.script_count} 脚本</div><div class="muted small">设备 ${r.android_summary.device_count} · 页面 ${r.android_summary.page_snapshot_count} · Crash ${r.android_summary.total_crashes} / ANR ${r.android_summary.total_anrs}</div></div>`
          : ""
      }
    </div>
    <div class="grid-2">
      <div class="card">
        <h3>测试执行通过率趋势</h3>
        ${renderTrendBars(r.execution_summary.pass_rate_trend, "暂无自动化测试执行历史。")}
      </div>
      <div class="card">
        <h3>Mutation Score 趋势</h3>
        ${renderTrendBars(r.mutation_summary.score_trend, "暂无 Mutation Testing 历史任务。")}
      </div>
    </div>
  `;
}

/* ==================== v1.0.0 Runtime Config Modal ==================== */
async function openConfigModal() {
  const cfg = await api("/api/config/llm");
  $("#cfg-provider").value = cfg.llm_provider;
  $("#cfg-base-url").value = cfg.llm_base_url;
  $("#cfg-model").value = cfg.llm_model;
  $("#cfg-fallback").value = cfg.llm_fallback_models;
  $("#cfg-api-key").value = "";
  $("#cfg-key-mask").textContent = cfg.has_api_key ? `已配置 (${cfg.api_key_masked})` : "未配置";
  $("#cfg-llm-timeout").value = cfg.llm_timeout_seconds;
  $("#cfg-exec-timeout").value = cfg.execution_timeout_seconds;
  setFeedback("#cfg-feedback", "", "");
  $("#config-modal").classList.remove("hidden");
}

async function saveRuntimeConfig(e) {
  e.preventDefault();
  try {
    const payload = {
      llm_provider: $("#cfg-provider").value,
      llm_base_url: $("#cfg-base-url").value.trim(),
      llm_model: $("#cfg-model").value.trim(),
      llm_fallback_models: $("#cfg-fallback").value.trim(),
      llm_timeout_seconds: Number($("#cfg-llm-timeout").value) || 180,
      execution_timeout_seconds: Number($("#cfg-exec-timeout").value) || 30,
    };
    const keyVal = $("#cfg-api-key").value.trim();
    if (keyVal) payload.llm_api_key = keyVal;
    const updated = await api("/api/config/llm", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    $("#cfg-key-mask").textContent = updated.has_api_key ? `已配置 (${updated.api_key_masked})` : "未配置";
    $("#cfg-api-key").value = "";
    setFeedback("#cfg-feedback", "ok", `配置已保存并热生效！当前引擎：${updated.active_provider}`);
    showToast(`配置已热更新：${updated.active_provider}`);
    await loadHealth();
  } catch (err) {
    setFeedback("#cfg-feedback", "error", `保存失败：${err.message}`);
  }
}

async function testLLMConnectivity() {
  const btn = $("#btn-test-llm");
  btn.disabled = true;
  setFeedback("#cfg-feedback", "info", "正在测试模型连通性（5-token 探测）...");
  try {
    const res = await api("/api/config/llm/test", { method: "POST" });
    setFeedback("#cfg-feedback", res.ok ? "ok" : "error", res.message);
  } catch (err) {
    setFeedback("#cfg-feedback", "error", err.message);
  } finally {
    btn.disabled = false;
  }
}

/* ==================== v1.1.0 Android Automation ==================== */
function switchAndroidSubtab(name) {
  state.androidSubtab = name;
  $$("#android-subtabs .subtab").forEach((b) => b.classList.toggle("active", b.dataset.subtab === name));
  $$(".android-subpanel").forEach((p) => p.classList.toggle("active", p.id === `android-sub-${name}`));
}

async function loadAndroidEnvironment() {
  const banner = $("#android-env-banner");
  try {
    const env = await api("/api/android/environment");
    banner.innerHTML = `
      <div class="meta-row" style="margin-top:0;">
        <span class="badge ${env.adb_available ? "badge-ok" : "badge-warn"}">ADB: ${env.adb_available ? "可用 (" + env.connected_devices + " 在线)" : "离线模式"}</span>
        <span class="badge ${env.appium_sdk_installed ? "badge-ok" : "badge-neutral"}">Appium SDK: ${env.appium_sdk_installed ? "已安装" : "未安装"}</span>
        <span class="badge ${env.appium_server_reachable ? "badge-ok" : "badge-neutral"}">Appium Server: ${env.appium_server_reachable ? "运行中" : "未连接"}</span>
        <span class="badge ${env.uiautomator2_sdk_installed ? "badge-ok" : "badge-neutral"}">UIAutomator2 SDK: ${env.uiautomator2_sdk_installed ? "已安装" : "未安装"}</span>
      </div>
      ${env.notes.length ? `<div class="muted small" style="margin-top:6px;">${env.notes.map((n) => `• ${escapeHtml(n)}`).join("<br/>")}</div>` : ""}
    `;
  } catch (err) {
    banner.textContent = `环境检测失败：${err.message}`;
  }
}

async function loadAndroidWorkspace() {
  if (!state.currentProjectId) return;
  await Promise.all([
    loadAndroidEnvironment(),
    loadAndroidDevices(),
    loadAndroidPages(),
    loadAndroidFlows(),
    loadAndroidScripts(),
    loadAndroidExecutions(),
    loadAndroidLogs(),
  ]);
}

async function loadAndroidDevices() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/android/devices`);
  const box = $("#android-devices-list");
  if (!items.length) {
    box.innerHTML = '<p class="muted">暂无纳管 Android 设备。可点击「扫描本地 ADB 设备」或手动登记设备。</p>';
    return;
  }
  box.innerHTML = items
    .map(
      (d) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(d.alias || d.model || d.serial)} <code>${escapeHtml(d.serial)}</code></div>
            <div class="meta-row">
              <span class="badge ${d.status === "device" ? "badge-ok" : "badge-warn"}">${escapeHtml(d.status)}</span>
              ${d.brand || d.model ? `<span class="tag">${escapeHtml((d.brand + " " + d.model).trim())}</span>` : ""}
              ${d.android_version ? `<span class="tag">Android ${escapeHtml(d.android_version)} (API ${escapeHtml(d.api_level || "-")})</span>` : ""}
              ${d.resolution ? `<span class="tag">${escapeHtml(d.resolution)}</span>` : ""}
              ${d.battery_level !== null ? `<span class="tag">电量 ${d.battery_level}%</span>` : ""}
              ${d.current_package ? `<span class="muted small">当前前台: ${escapeHtml(d.current_package)}/${escapeHtml(d.current_activity)}</span>` : ""}
            </div>
          </div>
          <div class="btn-group">
            <button class="btn btn-danger btn-sm" onclick="deleteAndroidDevice('${d.device_id}')">移除</button>
          </div>
        </div>
      </div>`
    )
    .join("");
}

window.deleteAndroidDevice = async (deviceId) => {
  await api(`/api/projects/${state.currentProjectId}/android/devices/${deviceId}`, { method: "DELETE" });
  showToast("已移除设备");
  await loadAndroidDevices();
};

async function discoverAndroidDevices() {
  const res = await api(`/api/projects/${state.currentProjectId}/android/devices/discover`, { method: "POST" });
  showToast(res.message);
  await loadAndroidDevices();
}

async function registerAndroidDevice(e) {
  e.preventDefault();
  try {
    await api(`/api/projects/${state.currentProjectId}/android/devices`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        serial: $("#and-dev-serial").value.trim(),
        model: $("#and-dev-model").value.trim(),
        android_version: $("#and-dev-ver").value.trim(),
        resolution: $("#and-dev-res").value.trim(),
        status: "device",
      }),
    });
    $("#and-dev-serial").value = "";
    showToast("设备登记成功");
    await loadAndroidDevices();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadSampleAndroidPageXml() {
  const sample = await api("/api/android/samples/page-xml");
  $("#and-page-name").value = sample.page_name;
  $("#and-page-pkg").value = sample.package_name;
  $("#and-page-act").value = sample.activity_name;
  $("#and-page-xml").value = sample.xml_content;
  setFeedback("#and-page-feedback", "info", "已载入示例登录页 UI 层级 XML，可直接点击「解析页面结构」。");
}

async function analyzeAndroidPage() {
  const pid = state.currentProjectId;
  const pageName = $("#and-page-name").value.trim() || "Android 页面快照";
  const captureLive = $("#and-page-live").checked;
  const xml = $("#and-page-xml").value.trim();
  if (!captureLive && !xml) {
    setFeedback("#and-page-feedback", "warn", "请先粘贴 XML 内容或点击「载入示例登录页 XML」。");
    return;
  }
  try {
    const page = await api(`/api/projects/${pid}/android/pages/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        page_name: pageName,
        package_name: $("#and-page-pkg").value.trim(),
        activity_name: $("#and-page-act").value.trim(),
        device_serial: $("#and-page-serial").value.trim(),
        xml_content: xml,
        capture_from_device: captureLive,
      }),
    });
    setFeedback("#and-page-feedback", "ok", `页面解析完成：${page.page_summary}`);
    showToast(`解析成功：提取 ${page.elements.length} 个控件`);
    await loadAndroidPages();
  } catch (err) {
    setFeedback("#and-page-feedback", "error", err.message);
  }
}

async function loadAndroidPages() {
  const pid = state.currentProjectId;
  state.androidPages = await api(`/api/projects/${pid}/android/pages`);
  const sel = $("#and-flow-page-select");
  sel.innerHTML = state.androidPages.length
    ? state.androidPages.map((p) => `<option value="${escapeHtml(p.page_id)}">${escapeHtml(p.page_name)} (${escapeHtml(p.page_id)})</option>`).join("")
    : '<option value="">请先解析至少一个页面结构</option>';

  const box = $("#android-pages-list");
  if (!state.androidPages.length) {
    box.innerHTML = '<p class="muted">暂无已解析的 Android 页面快照。</p>';
    return;
  }
  box.innerHTML = state.androidPages
    .map(
      (p) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(p.page_id)} · ${escapeHtml(p.page_name)}</div>
            <div class="meta-row">
              <span class="tag">${escapeHtml(p.package_name || "未知包名")}</span>
              ${p.activity_name ? `<span class="tag">${escapeHtml(p.activity_name)}</span>` : ""}
              <span class="badge badge-ok">控件 ${p.elements.length}（交互 ${p.interactive_count}）</span>
              ${p.accessibility_warnings.length ? `<span class="badge badge-warn">风险提示 ${p.accessibility_warnings.length}</span>` : ""}
            </div>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="jumpDesignFlowForPage('${p.page_id}')">去设计 UI 测试步骤 →</button>
        </div>
        <p class="small muted" style="margin:6px 0;">${escapeHtml(p.page_summary)}</p>
        ${
          p.accessibility_warnings.length
            ? `<div class="ambiguity-box"><strong>可测试性/定位风险：</strong><br/>${p.accessibility_warnings.map((w) => `• ${escapeHtml(w)}`).join("<br/>")}</div>`
            : ""
        }
        <div class="table-wrap" style="margin-top:8px;">
          <table>
            <thead><tr><th>ID</th><th>角色</th><th>文本 / 描述</th><th>推荐定位器 (稳定度)</th><th>Bounds</th></tr></thead>
            <tbody>
              ${p.elements
                .slice(0, 15)
                .map(
                  (el) => `
                <tr>
                  <td><code>${escapeHtml(el.element_id)}</code></td>
                  <td><span class="tag">${escapeHtml(el.role)}</span></td>
                  <td>${escapeHtml(el.text || el.content_desc || el.class_name.split(".").pop())}</td>
                  <td><code>${escapeHtml(el.recommended_locator.strategy)}=${escapeHtml(el.recommended_locator.value)}</code> <span class="badge ${el.recommended_locator.stability_score >= 85 ? "badge-ok" : "badge-warn"}">${el.recommended_locator.stability_score}</span></td>
                  <td class="muted small">${escapeHtml(el.bounds)}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>`
    )
    .join("");
}

window.jumpDesignFlowForPage = (pageId) => {
  $("#and-flow-page-select").value = pageId;
  switchAndroidSubtab("flows");
};

async function designAndroidFlow() {
  const pid = state.currentProjectId;
  const pageId = $("#and-flow-page-select").value;
  if (!pageId) {
    setFeedback("#and-flow-feedback", "warn", "请先在「2. 页面结构分析」解析一个 Android 页面。");
    return;
  }
  try {
    const flow = await api(`/api/projects/${pid}/android/flows/design`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        page_id: pageId,
        flow_name: $("#and-flow-name").value.trim(),
        scenario_goal: $("#and-flow-goal").value.trim(),
        include_negative_case: $("#and-flow-negative").checked,
      }),
    });
    setFeedback("#and-flow-feedback", "ok", `已生成 ${flow.steps.length} 步 UI 测试流程 (${flow.flow_id} · ${flow.provider_used})。`);
    showToast(`UI 步骤设计完成：共 ${flow.steps.length} 步`);
    await loadAndroidFlows();
  } catch (err) {
    setFeedback("#and-flow-feedback", "error", err.message);
  }
}

async function loadAndroidFlows() {
  const pid = state.currentProjectId;
  state.androidFlows = await api(`/api/projects/${pid}/android/flows`);
  const sel = $("#and-script-flow-select");
  sel.innerHTML = state.androidFlows.length
    ? state.androidFlows.map((f) => `<option value="${escapeHtml(f.flow_id)}">${escapeHtml(f.name)} (${escapeHtml(f.flow_id)})</option>`).join("")
    : '<option value="">请先设计至少一条 UI 步骤流</option>';

  const box = $("#android-flows-list");
  if (!state.androidFlows.length) {
    box.innerHTML = '<p class="muted">暂无 UI 测试步骤流，请在上方选择页面后点击生成。</p>';
    return;
  }
  box.innerHTML = state.androidFlows
    .map(
      (f) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(f.flow_id)} · ${escapeHtml(f.name)}</div>
            <div class="meta-row">
              <span class="tag">${escapeHtml(f.package_name || "Android App")}</span>
              <span class="tag">${f.steps.length} 步骤</span>
              <span class="muted small">引擎: ${escapeHtml(f.provider_used)}</span>
            </div>
          </div>
          <div class="btn-group">
            <button class="btn btn-secondary btn-sm" onclick="jumpCodegenForFlow('${f.flow_id}')">去生成 Appium/U2 代码 →</button>
            <button class="btn btn-danger btn-sm" onclick="deleteAndroidFlow('${f.flow_id}')">删除</button>
          </div>
        </div>
        <div class="table-wrap" style="margin-top:8px;">
          <table>
            <thead><tr><th>#</th><th>动作</th><th>步骤说明</th><th>定位策略与值</th><th>输入 / 预期结果</th></tr></thead>
            <tbody>
              ${f.steps
                .map(
                  (s) => `
                <tr>
                  <td>${s.step_no}</td>
                  <td><span class="tag">${escapeHtml(s.action)}</span></td>
                  <td>${escapeHtml(s.target_description)}</td>
                  <td><code>${escapeHtml(s.locator_strategy)}=${escapeHtml(s.locator_value)}</code></td>
                  <td class="small">${s.input_value ? `<div>输入: <code>${escapeHtml(s.input_value)}</code></div>` : ""}${escapeHtml(s.expected_result)}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>`
    )
    .join("");
}

window.jumpCodegenForFlow = (flowId) => {
  $("#and-script-flow-select").value = flowId;
  switchAndroidSubtab("scripts");
};

window.deleteAndroidFlow = async (flowId) => {
  await api(`/api/projects/${state.currentProjectId}/android/flows/${flowId}`, { method: "DELETE" });
  showToast("已删除 UI 测试步骤流");
  await loadAndroidFlows();
};

async function generateAndroidScript() {
  const pid = state.currentProjectId;
  const flowId = $("#and-script-flow-select").value;
  if (!flowId) {
    setFeedback("#and-script-feedback", "warn", "请先在「3. UI 测试步骤设计」生成一条测试流程。");
    return;
  }
  try {
    const script = await api(`/api/projects/${pid}/android/scripts/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        flow_id: flowId,
        framework: $("#and-script-framework").value,
        device_serial: $("#and-script-device").value.trim(),
      }),
    });
    state.selectedAndroidScriptId = script.script_id;
    setFeedback("#and-script-feedback", "ok", `已生成 ${script.framework} 自动化脚本 ${script.script_id}。`);
    showToast("Android 自动化脚本生成成功");
    await loadAndroidScripts();
    openAndroidScriptEditor(script.script_id);
  } catch (err) {
    setFeedback("#and-script-feedback", "error", err.message);
  }
}

async function loadAndroidScripts() {
  const pid = state.currentProjectId;
  state.androidScripts = await api(`/api/projects/${pid}/android/scripts`);
  const box = $("#android-scripts-list");
  if (!state.androidScripts.length) {
    box.innerHTML = '<p class="muted">暂无 Android 自动化脚本。</p>';
    return;
  }
  box.innerHTML = state.androidScripts
    .map(
      (s) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(s.script_id)} · ${escapeHtml(s.name)}</div>
            <div class="meta-row">
              <span class="tag">${escapeHtml(s.framework)}</span>
              <span class="badge ${s.review_status === "Approved" ? "badge-ok" : "badge-warn"}">${escapeHtml(s.review_status)}</span>
              <span class="badge ${s.syntax_valid && s.security_passed ? "badge-ok" : "badge-danger"}">门禁: ${s.syntax_valid && s.security_passed ? "通过" : "异常"}</span>
              <span class="muted small">v${s.version} · ${escapeHtml(s.provider_used)}</span>
            </div>
          </div>
          <div class="btn-group">
            <button class="btn btn-ghost btn-sm" onclick="openAndroidScriptEditor('${s.script_id}')">查看/编辑与执行</button>
          </div>
        </div>
      </div>`
    )
    .join("");
}

window.openAndroidScriptEditor = (scriptId) => {
  const s = state.androidScripts.find((x) => x.script_id === scriptId);
  if (!s) return;
  state.selectedAndroidScriptId = scriptId;
  $("#and-editor-title").textContent = `Android 脚本编辑器 · ${s.script_id} (${s.framework})`;
  $("#and-script-meta").innerHTML = `
    <span class="badge ${s.syntax_valid ? "badge-ok" : "badge-danger"}">语法: ${s.syntax_valid ? "通过" : "失败"}</span>
    <span class="badge ${s.static_passed ? "badge-ok" : "badge-warn"}">静态: ${s.static_passed ? "通过" : "提示"}</span>
    <span class="badge ${s.security_passed ? "badge-ok" : "badge-danger"}">安全: ${s.security_passed ? "通过" : "拦截"}</span>
    <span class="badge ${s.review_status === "Approved" ? "badge-ok" : "badge-warn"}">审核: ${escapeHtml(s.review_status)}</span>
  `;
  $("#and-script-code").value = s.code;
  $("#android-script-editor-card").classList.remove("hidden");
};

async function saveAndroidScript() {
  if (!state.selectedAndroidScriptId) return;
  try {
    const updated = await api(
      `/api/projects/${state.currentProjectId}/android/scripts/${state.selectedAndroidScriptId}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: $("#and-script-code").value }),
      }
    );
    showToast(`脚本已保存 (v${updated.version})`);
    await loadAndroidScripts();
    openAndroidScriptEditor(updated.script_id);
  } catch (err) {
    showToast(err.message);
  }
}

async function approveAndroidScript() {
  if (!state.selectedAndroidScriptId) return;
  try {
    const updated = await api(
      `/api/projects/${state.currentProjectId}/android/scripts/${state.selectedAndroidScriptId}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_status: "Approved" }),
      }
    );
    showToast("脚本审核已通过 (Approved)");
    await loadAndroidScripts();
    openAndroidScriptEditor(updated.script_id);
  } catch (err) {
    showToast(err.message);
  }
}

async function executeSelectedAndroidScript() {
  if (!state.selectedAndroidScriptId) return;
  try {
    const exec = await api(
      `/api/projects/${state.currentProjectId}/android/scripts/${state.selectedAndroidScriptId}/execute`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: $("#and-exec-mode").value,
          device_serial: $("#and-script-device").value.trim(),
        }),
      }
    );
    showToast(`Android 执行完成：${exec.status} (${exec.passed_count}/${exec.total_count})`);
    await loadAndroidExecutions();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadAndroidExecutions() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/android/executions`);
  const box = $("#android-executions-list");
  if (!items.length) {
    box.innerHTML = '<p class="muted">暂无 Android 自动化执行记录。</p>';
    return;
  }
  box.innerHTML = items
    .map(
      (ex) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(ex.execution_id)} · ${escapeHtml(ex.script_id)}</div>
            <div class="meta-row">
              <span class="badge ${ex.status === "Passed" ? "badge-ok" : "badge-danger"}">${escapeHtml(ex.status)}</span>
              <span class="tag">${escapeHtml(ex.mode)} / ${escapeHtml(ex.framework)}</span>
              <span class="tag">通过 ${ex.passed_count}/${ex.total_count}</span>
              ${ex.crash_count ? `<span class="badge badge-danger">Crash ${ex.crash_count}</span>` : ""}
              ${ex.anr_count ? `<span class="badge badge-danger">ANR ${ex.anr_count}</span>` : ""}
              <span class="muted small">${ex.duration_ms}ms</span>
            </div>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="diagnoseAndroidExecution('${ex.execution_id}')">AI 失败分析</button>
        </div>
        ${ex.stdout ? `<div class="small muted" style="margin-top:6px;">${escapeHtml(ex.stdout)}</div>` : ""}
        ${
          ex.step_results
            .filter((sr) => sr.status !== "Passed")
            .map(
              (sr) =>
                `<div class="ambiguity-box"><strong>${escapeHtml(sr.node_id)} (${escapeHtml(sr.status)})：</strong>${escapeHtml(sr.error_message)}</div>`
            )
            .join("")
        }
      </div>`
    )
    .join("");
}

window.diagnoseAndroidExecution = async (executionId) => {
  switchAndroidSubtab("ai-diag");
  try {
    const res = await api(`/api/projects/${state.currentProjectId}/android/failure-analysis`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ execution_id: executionId }),
    });
    renderAndroidFailureDiagnosis(res);
    showToast(`AI 诊断完成：${res.category}`);
  } catch (err) {
    showToast(err.message);
  }
};

async function loadSampleAndroidLogcat() {
  const sample = await api("/api/android/samples/logcat");
  $("#and-log-title").value = sample.title;
  $("#and-log-pkg").value = sample.package_filter;
  $("#and-log-content").value = sample.logcat_content;
  setFeedback("#and-log-feedback", "info", "已载入含 Java Crash / Native Crash / ANR / 网络异常的示例 Logcat，点击「分析日志与崩溃/ANR」查看报告。");
}

async function analyzeAndroidLogcat() {
  const pid = state.currentProjectId;
  const captureLive = $("#and-log-live").checked;
  const content = $("#and-log-content").value.trim();
  if (!captureLive && !content) {
    setFeedback("#and-log-feedback", "warn", "请粘贴 Logcat 日志或点击「载入示例 Logcat」。");
    return;
  }
  try {
    const res = await api(`/api/projects/${pid}/android/logs/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: $("#and-log-title").value.trim() || "Android Logcat 分析",
        package_filter: $("#and-log-pkg").value.trim(),
        min_level: $("#and-log-level").value,
        device_serial: $("#and-log-serial").value.trim(),
        logcat_content: content,
        capture_from_device: captureLive,
      }),
    });
    setFeedback("#and-log-feedback", "ok", res.summary);
    showToast(`分析完成：Crash ${res.crash_count}，ANR ${res.anr_count}`);
    await loadAndroidLogs();
  } catch (err) {
    setFeedback("#and-log-feedback", "error", err.message);
  }
}

async function loadAndroidLogs() {
  const pid = state.currentProjectId;
  const items = await api(`/api/projects/${pid}/android/logs`);
  const box = $("#android-logs-list");
  if (!items.length) {
    box.innerHTML = '<p class="muted">暂无 Logcat 日志分析报告。</p>';
    return;
  }
  box.innerHTML = items
    .map(
      (r) => `
      <div class="item-card">
        <div class="item-head">
          <div>
            <div class="item-title">${escapeHtml(r.analysis_id)} · ${escapeHtml(r.title)}</div>
            <div class="meta-row">
              <span class="badge ${r.crash_count > 0 ? "badge-danger" : "badge-ok"}">Crash: ${r.crash_count}</span>
              <span class="badge ${r.anr_count > 0 ? "badge-danger" : "badge-ok"}">ANR: ${r.anr_count}</span>
              <span class="tag">解析 ${r.parsed_lines}/${r.total_lines} 行</span>
              ${Object.entries(r.level_counts).map(([k, v]) => `<span class="tag">${escapeHtml(k)}: ${v}</span>`).join("")}
            </div>
          </div>
          <span class="muted small">${new Date(r.created_at).toLocaleString()}</span>
        </div>
        <p class="small" style="margin:6px 0;">${escapeHtml(r.summary)}</p>
        <div class="notice">${r.recommendations.map((x) => `<div>• ${escapeHtml(x)}</div>`).join("")}</div>
        ${
          r.stability_issues.length
            ? r.stability_issues
                .map(
                  (s) => `
              <div class="item-card" style="margin-top:8px; border-color:#fecaca;">
                <div class="meta-row" style="margin-top:0;">
                  <span class="badge badge-danger">${escapeHtml(s.issue_type)}</span>
                  <span class="tag">指纹 ${escapeHtml(s.fingerprint)}</span>
                  ${s.process_name ? `<span class="tag">${escapeHtml(s.process_name)} (PID ${escapeHtml(s.pid || "-")})</span>` : ""}
                  <span class="muted small">L${s.line_no}</span>
                </div>
                <div class="small" style="margin-top:6px;"><strong>异常/信号：</strong>${escapeHtml(s.exception_or_signal)}</div>
                <div class="small"><strong>原因：</strong>${escapeHtml(s.reason)}</div>
                ${s.top_frame ? `<div class="small"><strong>顶层业务帧：</strong><code>${escapeHtml(s.top_frame)}</code></div>` : ""}
                <div class="small"><strong>修复建议：</strong>${escapeHtml(s.suggestion)}</div>
                <div class="stack-trace">${escapeHtml(s.stack_trace)}</div>
              </div>`
                )
                .join("")
            : ""
        }
      </div>`
    )
    .join("");
}

async function runAdhocAndroidFailureDiag() {
  const pid = state.currentProjectId;
  const errLog = $("#and-diag-error").value.trim();
  const logcat = $("#and-diag-logcat").value.trim();
  const pageId = state.androidPages.length ? state.androidPages[0].page_id : null;
  if (!errLog && !logcat) {
    showToast("请先输入失败报错或 Logcat 日志");
    return;
  }
  try {
    const res = await api(`/api/projects/${pid}/android/failure-analysis`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        error_log: errLog,
        logcat_content: logcat,
        page_id: pageId,
      }),
    });
    renderAndroidFailureDiagnosis(res);
  } catch (err) {
    showToast(err.message);
  }
}

function renderAndroidFailureDiagnosis(res) {
  const box = $("#android-ai-diag-result");
  box.innerHTML = `
    <div class="item-card">
      <div class="meta-row" style="margin-top:0;">
        <span class="badge badge-danger">失败归因: ${escapeHtml(res.category)}</span>
        <span class="badge ${res.severity === "High" ? "badge-danger" : "badge-warn"}">严重度: ${escapeHtml(res.severity)}</span>
        <span class="tag">置信度: ${Math.round(res.confidence * 100)}%</span>
        <span class="muted small">分析引擎: ${escapeHtml(res.provider_used)}</span>
      </div>
      <div class="item-body">
        <p><strong>根因分析：</strong>${escapeHtml(res.root_cause)}</p>
        <p><strong>业务影响：</strong>${escapeHtml(res.business_impact)}</p>
        ${res.evidence.length ? `<strong>关键证据链：</strong><ul>${res.evidence.map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul>` : ""}
        ${res.locator_diagnostics.length ? `<strong>定位器诊断：</strong><ul>${res.locator_diagnostics.map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ul>` : ""}
        ${res.script_fix_suggestions.length ? `<strong>自动化脚本优化建议：</strong><ul>${res.script_fix_suggestions.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>` : ""}
        ${res.dev_handoff_suggestions.length ? `<strong>开发排查/提单建议：</strong><ul>${res.dev_handoff_suggestions.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>` : ""}
      </div>
    </div>
  `;
}

(async function init() {
  bindEvents();
  await loadHealth();
  await loadProjects();
})();
