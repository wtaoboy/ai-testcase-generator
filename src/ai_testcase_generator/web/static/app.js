const state = {
  projects: [],
  currentProjectId: null,
  activeTab: "dashboard",
  suites: [],
  selectedSuiteId: null,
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

(async function init() {
  bindEvents();
  await loadHealth();
  await loadProjects();
})();
