"""Pydantic v2 domain and API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ai_testcase_generator.domain.enums import (
    AndroidDeviceStatus,
    AndroidExecutionMode,
    AndroidFailureCategory,
    AndroidFramework,
    AndroidLocatorStrategy,
    AndroidStabilityType,
    AndroidUIAction,
    AutomationStatus,
    CaseType,
    CodegenMode,
    DesignMethod,
    ExecutionScope,
    ExecutionStatus,
    MutantStatus,
    MutationOperator,
    Priority,
    ProjectStatus,
    RepairStatus,
    RequirementStatus,
    ReviewStatus,
    RiskLevel,
    SuiteReviewStatus,
    TestDimension,
)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    ai_model: str = Field(default="local-rule-engine", max_length=100)
    tech_stack: str = Field(default="Python + pytest", max_length=100)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    ai_model: str | None = Field(default=None, max_length=100)
    tech_stack: str | None = Field(default=None, max_length=100)
    status: ProjectStatus | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    ai_model: str
    tech_stack: str
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime


class OperationLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    action: str
    target_type: str
    target_id: str
    detail: str
    created_at: datetime


class RequirementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    module: str = Field(default="核心模块", max_length=100)
    preconditions: list[str] = Field(default_factory=list)
    business_rules: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    priority: Priority = Priority.P1
    source_file: str = Field(default="manual")
    source_location: str = Field(default="手动录入")


class RequirementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    module: str | None = Field(default=None, max_length=100)
    preconditions: list[str] | None = None
    business_rules: list[str] | None = None
    constraints: list[str] | None = None
    ambiguities: list[str] | None = None
    priority: Priority | None = None
    status: RequirementStatus | None = None
    change_note: str = Field(default="手动编辑需求", max_length=300)


class RequirementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    requirement_id: str
    project_id: str
    title: str
    description: str
    module: str
    preconditions: list[str]
    business_rules: list[str]
    constraints: list[str]
    ambiguities: list[str]
    priority: Priority
    status: RequirementStatus
    source_file: str
    source_location: str
    version: int
    created_at: datetime
    updated_at: datetime


class ParseTextRequest(BaseModel):
    source_name: str = Field(default="pasted_requirement.md", max_length=200)
    content: str = Field(min_length=1)


class ParseDocumentResponse(BaseModel):
    source_file: str
    extracted_sections: int
    requirements: list[RequirementRead]
    provider_used: str


class TestPointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    test_point_id: str
    project_id: str
    requirement_id: str
    title: str
    module: str
    dimension: TestDimension
    design_method: DesignMethod
    description: str
    priority: Priority
    created_at: datetime


class GenerateTestPointsRequest(BaseModel):
    requirement_ids: list[str] = Field(default_factory=list)
    dimensions: list[TestDimension] = Field(default_factory=list)


class GenerateTestCasesRequest(BaseModel):
    requirement_ids: list[str] = Field(default_factory=list)
    test_point_ids: list[str] = Field(default_factory=list)
    overwrite_existing: bool = False


class TestCaseCreate(BaseModel):
    requirement_id: str
    test_point_id: str | None = None
    title: str = Field(min_length=1, max_length=250)
    module: str = Field(default="核心模块", max_length=100)
    case_type: CaseType = CaseType.NORMAL
    priority: Priority = Priority.P1
    preconditions: list[str] = Field(default_factory=list)
    test_data: dict[str, Any] = Field(default_factory=dict)
    steps: list[str] = Field(default_factory=list)
    expected_result: str = Field(default="")
    tags: list[str] = Field(default_factory=list)
    automation_status: AutomationStatus = AutomationStatus.AUTOMATABLE
    source: str = Field(default="manual")


class TestCaseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=250)
    module: str | None = Field(default=None, max_length=100)
    case_type: CaseType | None = None
    priority: Priority | None = None
    preconditions: list[str] | None = None
    test_data: dict[str, Any] | None = None
    steps: list[str] | None = None
    expected_result: str | None = None
    tags: list[str] | None = None
    automation_status: AutomationStatus | None = None
    review_status: ReviewStatus | None = None
    change_note: str = Field(default="手动修改用例", max_length=300)


class TestCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    case_id: str
    project_id: str
    requirement_id: str
    test_point_id: str | None
    title: str
    module: str
    case_type: CaseType
    priority: Priority
    preconditions: list[str]
    test_data: dict[str, Any]
    steps: list[str]
    expected_result: str
    tags: list[str]
    automation_status: AutomationStatus
    review_status: ReviewStatus
    source: str
    version: int
    created_at: datetime
    updated_at: datetime


class QualityIssue(BaseModel):
    case_id: str
    case_title: str
    check_item: str
    severity: RiskLevel
    message: str
    suggestion: str


class CaseQualitySummary(BaseModel):
    case_id: str
    title: str
    score: int = Field(ge=0, le=100)
    risk_level: RiskLevel
    issues: list[QualityIssue]


class QualityReport(BaseModel):
    project_id: str
    total_cases: int
    average_score: float
    overall_risk_level: RiskLevel
    issue_count: int
    issue_distribution: dict[str, int]
    case_summaries: list[CaseQualitySummary]
    issues: list[QualityIssue]
    recommendations: list[str]


class TraceabilityItem(BaseModel):
    requirement_id: str
    requirement_title: str
    module: str
    priority: Priority
    test_point_count: int
    test_case_count: int
    approved_case_count: int
    covered: bool
    test_point_ids: list[str]
    case_ids: list[str]


class CoverageReport(BaseModel):
    project_id: str
    total_requirements: int
    covered_requirements: int
    uncovered_requirements: int
    requirement_coverage_rate: float
    total_test_points: int
    covered_test_points: int
    uncovered_test_points: int
    test_point_coverage_rate: float
    note: str
    traceability: list[TraceabilityItem]


class PytestCodegenRequest(BaseModel):
    case_ids: list[str] = Field(default_factory=list)
    only_approved: bool = True
    suite_name: str = Field(default="", max_length=150)
    codegen_mode: CodegenMode = CodegenMode.API_REAL
    target_base_url: str = Field(default="", max_length=300)
    api_spec: str = Field(default="")
    target_module_name: str = Field(default="target_module", max_length=80)
    target_source_code: str = Field(default="")
    save_suite: bool = True


class PytestCodegenResponse(BaseModel):
    project_id: str
    suite_id: str | None = None
    codegen_mode: CodegenMode = CodegenMode.API_REAL
    generated_case_ids: list[str]
    code: str
    test_data: dict[str, Any] = Field(default_factory=dict)
    provider_used: str = "local-rule-engine"
    fallback_reason: str = ""
    syntax_valid: bool
    static_passed: bool = True
    static_findings: list[str] = Field(default_factory=list)
    security_passed: bool
    security_findings: list[str]
    warning: str


class TestSuiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    code: str | None = None
    target_base_url: str | None = None
    target_source_code: str | None = None
    review_status: SuiteReviewStatus | None = None
    change_note: str = Field(default="更新自动化测试套件", max_length=300)


class TestSuiteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    suite_id: str
    project_id: str
    name: str
    framework: str
    codegen_mode: CodegenMode = CodegenMode.API_REAL
    target_base_url: str = ""
    target_module_name: str = "target_module"
    target_source_code: str = ""
    api_spec: str = ""
    code: str
    test_data: dict[str, Any]
    case_ids: list[str]
    case_mappings: dict[str, dict[str, str]]
    syntax_valid: bool
    static_passed: bool
    static_findings: list[str]
    security_passed: bool
    security_findings: list[str]
    review_status: SuiteReviewStatus
    version: int
    created_at: datetime
    updated_at: datetime


class ExecuteSuiteRequest(BaseModel):
    scope: ExecutionScope = ExecutionScope.ALL
    case_ids: list[str] = Field(default_factory=list)
    module: str | None = None
    tag: str | None = None
    target_base_url: str | None = Field(default=None, max_length=300)
    auth_token: str | None = Field(default=None, max_length=500)
    timeout_seconds: int | None = Field(default=None, ge=3, le=120)


class ExecutionItemTrace(BaseModel):
    suite_id: str
    suite_name: str
    case_id: str | None
    case_title: str | None
    test_point_id: str | None
    requirement_id: str | None
    requirement_title: str | None


class TestExecutionItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_id: str
    node_id: str
    case_id: str | None
    requirement_id: str | None
    test_point_id: str | None
    module: str
    status: ExecutionStatus
    duration_ms: int
    failure_assertion: str
    error_message: str
    traceback: str
    trace: ExecutionItemTrace | None = None


class TestExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    execution_id: str
    project_id: str
    suite_id: str
    scope: ExecutionScope
    scope_filter: str
    status: ExecutionStatus
    total_count: int
    passed_count: int
    failed_count: int
    error_count: int
    skipped_count: int
    duration_ms: int
    stdout: str
    stderr: str
    items: list[TestExecutionItemRead] = Field(default_factory=list)
    created_at: datetime


class FailureAnalysisItem(BaseModel):
    case_id: str | None
    node_id: str
    failure_assertion: str
    root_cause: str
    business_impact: str
    suggestion: str
    requirement_id: str | None = None
    test_point_id: str | None = None


class FailureAnalysisReport(BaseModel):
    execution_id: str
    suite_id: str
    failed_count: int
    provider_used: str
    summary: str
    analyses: list[FailureAnalysisItem]


class RepairRequest(BaseModel):
    case_id: str | None = None
    auto_apply: bool = False
    custom_proposed_code: str | None = None


class RepairRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    repair_id: str
    project_id: str
    suite_id: str
    execution_id: str
    target_case_id: str | None
    status: RepairStatus
    reason: str
    business_impact: str
    suggestion: str
    before_code: str
    after_code: str
    diff_text: str
    guard_passed: bool
    guard_findings: list[str]
    applied: bool
    rerun_execution_id: str | None
    provider_used: str
    created_at: datetime


class ProjectDashboardReport(BaseModel):
    project: ProjectRead
    requirement_count: int
    confirmed_requirement_count: int
    test_point_count: int
    test_case_count: int
    suite_count: int = 0
    execution_count: int = 0
    latest_pass_rate: float | None = None
    repair_count: int = 0
    mutation_task_count: int = 0
    latest_mutation_score: float | None = None
    case_status_distribution: dict[str, int]
    case_type_distribution: dict[str, int]
    module_distribution: dict[str, int]
    coverage: CoverageReport
    quality: QualityReport


class MutationTaskCreate(BaseModel):
    name: str = Field(default="变异测试任务", min_length=1, max_length=150)
    target_module_name: str = Field(default="target_module", min_length=1, max_length=80)
    target_code: str = Field(min_length=10)
    test_code: str = Field(default="")
    suite_id: str | None = None
    operators: list[MutationOperator] = Field(default_factory=list)
    max_mutants: int = Field(default=30, ge=1, le=100)
    timeout_per_mutant: int = Field(default=5, ge=2, le=30)


class MutantResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mutant_id: str
    task_id: str
    operator: MutationOperator
    lineno: int
    original_snippet: str
    mutated_snippet: str
    diff_text: str
    status: MutantStatus
    duration_ms: int
    killed_by: list[str]
    related_case_ids: list[str]
    exclude_reason: str
    suggestion: str


class MutationTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str
    project_id: str
    suite_id: str | None
    name: str
    target_module_name: str
    target_code: str
    test_code: str
    total_mutants: int
    valid_mutants: int
    killed_count: int
    survived_count: int
    error_count: int
    timeout_count: int
    not_covered_count: int
    invalid_count: int
    excluded_reasons: dict[str, int]
    mutation_score: float
    baseline_passed: bool
    recommendations: list[str]
    mutants: list[MutantResultRead] = Field(default_factory=list)
    created_at: datetime


class TrendPoint(BaseModel):
    label: str
    timestamp: datetime
    value: float
    extra: str = ""


class RequirementAnalysisSummary(BaseModel):
    total: int
    confirmed: int
    draft: int
    with_ambiguities: int
    module_distribution: dict[str, int]
    priority_distribution: dict[str, int]


class TestDesignSummary(BaseModel):
    test_point_count: int
    test_case_count: int
    dimension_distribution: dict[str, int]
    design_method_distribution: dict[str, int]
    case_type_distribution: dict[str, int]
    review_status_distribution: dict[str, int]


class ExecutionReportSummary(BaseModel):
    total_executions: int
    passed_executions: int
    failed_executions: int
    average_pass_rate: float
    pass_rate_trend: list[TrendPoint]
    failure_rate_trend: list[TrendPoint]


class MutationReportSummary(BaseModel):
    total_tasks: int
    latest_score: float | None
    average_score: float
    total_survived: int
    score_trend: list[TrendPoint]


class RepairReportSummary(BaseModel):
    total_repairs: int
    success_count: int
    failed_count: int
    needs_review_count: int
    not_recommended_count: int
    success_rate: float


class AndroidReportSummary(BaseModel):
    device_count: int = 0
    page_snapshot_count: int = 0
    ui_flow_count: int = 0
    script_count: int = 0
    execution_count: int = 0
    execution_pass_rate: float = 0.0
    log_analysis_count: int = 0
    total_crashes: int = 0
    total_anrs: int = 0


class ReportCenterResponse(BaseModel):
    project: ProjectRead
    generated_at: datetime
    requirement_summary: RequirementAnalysisSummary
    test_design_summary: TestDesignSummary
    quality: QualityReport
    coverage: CoverageReport
    execution_summary: ExecutionReportSummary
    mutation_summary: MutationReportSummary
    repair_summary: RepairReportSummary
    android_summary: AndroidReportSummary | None = None


class RuntimeConfigRead(BaseModel):
    llm_provider: str
    llm_base_url: str
    llm_model: str
    llm_fallback_models: str
    llm_timeout_seconds: float
    llm_max_retries: int
    execution_timeout_seconds: int
    has_api_key: bool
    api_key_masked: str
    active_provider: str


class RuntimeConfigUpdate(BaseModel):
    llm_provider: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_fallback_models: str | None = None
    llm_timeout_seconds: float | None = Field(default=None, ge=5.0, le=300.0)
    llm_max_retries: int | None = Field(default=None, ge=0, le=5)
    execution_timeout_seconds: int | None = Field(default=None, ge=5, le=300)


class LLMConnectivityResult(BaseModel):
    ok: bool
    provider: str
    model_tested: str
    latency_ms: int
    message: str


# ==================== v1.1.0 Android Automation Schemas ====================


class AndroidEnvironmentStatus(BaseModel):
    adb_available: bool
    adb_path: str
    adb_version: str = ""
    connected_devices: int = 0
    appium_sdk_installed: bool = False
    uiautomator2_sdk_installed: bool = False
    appium_server_url: str = "http://127.0.0.1:4723"
    appium_server_reachable: bool = False
    notes: list[str] = Field(default_factory=list)


class AndroidDeviceCreate(BaseModel):
    serial: str = Field(min_length=1, max_length=120)
    alias: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=120)
    brand: str = Field(default="", max_length=80)
    android_version: str = Field(default="", max_length=32)
    api_level: str = Field(default="", max_length=16)
    resolution: str = Field(default="", max_length=64)
    status: AndroidDeviceStatus = AndroidDeviceStatus.OFFLINE
    is_emulator: bool = False
    notes: str = Field(default="", max_length=500)


class AndroidDeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: str
    project_id: str
    serial: str
    alias: str
    model: str
    brand: str
    android_version: str
    api_level: str
    resolution: str
    battery_level: int | None
    current_package: str
    current_activity: str
    status: AndroidDeviceStatus
    is_emulator: bool
    notes: str
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AndroidDeviceDiscoverResponse(BaseModel):
    adb_available: bool
    message: str
    discovered_count: int
    devices: list[AndroidDeviceRead]


class AndroidDeviceActionRequest(BaseModel):
    action: str = Field(pattern="^(start_activity|clear_app_data|capture_logcat|dump_ui)$")
    package_name: str = Field(default="", max_length=200)
    activity_name: str = Field(default="", max_length=200)
    max_lines: int = Field(default=300, ge=20, le=5000)


class AndroidDeviceActionResponse(BaseModel):
    ok: bool
    serial: str
    action: str
    message: str
    output: str = ""


class AndroidLocatorCandidate(BaseModel):
    strategy: AndroidLocatorStrategy
    value: str
    stability_score: int = Field(ge=0, le=100)
    note: str = ""


class AndroidUIElement(BaseModel):
    element_id: str
    resource_id: str = ""
    text: str = ""
    content_desc: str = ""
    class_name: str = ""
    package_name: str = ""
    bounds: str = ""
    center: list[int] = Field(default_factory=list)
    clickable: bool = False
    enabled: bool = True
    checkable: bool = False
    checked: bool = False
    scrollable: bool = False
    focusable: bool = False
    password: bool = False
    depth: int = 0
    role: str = "container"
    xpath: str = ""
    recommended_locator: AndroidLocatorCandidate
    locators: list[AndroidLocatorCandidate] = Field(default_factory=list)


class AndroidPageAnalyzeRequest(BaseModel):
    page_name: str = Field(min_length=1, max_length=150)
    package_name: str = Field(default="", max_length=200)
    activity_name: str = Field(default="", max_length=200)
    device_serial: str = Field(default="", max_length=120)
    xml_content: str = Field(default="")
    capture_from_device: bool = False


class AndroidPageSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_id: str
    project_id: str
    device_serial: str
    page_name: str
    package_name: str
    activity_name: str
    xml_content: str
    total_nodes: int
    interactive_count: int
    elements: list[AndroidUIElement]
    accessibility_warnings: list[str]
    page_summary: str
    created_at: datetime


class AndroidUIStep(BaseModel):
    step_no: int = Field(ge=1)
    action: AndroidUIAction
    target_description: str = Field(min_length=1, max_length=200)
    locator_strategy: AndroidLocatorStrategy = AndroidLocatorStrategy.ID
    locator_value: str = Field(default="", max_length=500)
    input_value: str = Field(default="", max_length=500)
    expected_result: str = Field(default="", max_length=500)
    timeout_sec: int = Field(default=10, ge=1, le=120)


class AndroidUIFlowDesignRequest(BaseModel):
    page_id: str
    flow_name: str = Field(default="", max_length=180)
    scenario_goal: str = Field(default="", max_length=1000)
    requirement_id: str | None = None
    case_id: str | None = None
    include_negative_case: bool = True


class AndroidUIFlowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    scenario_goal: str | None = Field(default=None, max_length=1000)
    preconditions: list[str] | None = None
    steps: list[AndroidUIStep] | None = None
    expected_outcome: str | None = None


class AndroidUIFlowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    flow_id: str
    project_id: str
    page_id: str
    requirement_id: str | None
    case_id: str | None
    name: str
    scenario_goal: str
    package_name: str
    activity_name: str
    preconditions: list[str]
    steps: list[AndroidUIStep]
    expected_outcome: str
    provider_used: str
    created_at: datetime
    updated_at: datetime


class AndroidCodegenRequest(BaseModel):
    flow_id: str
    framework: AndroidFramework = AndroidFramework.APPIUM_UIAUTOMATOR2
    script_name: str = Field(default="", max_length=150)
    device_serial: str = Field(default="", max_length=120)
    appium_server_url: str = Field(default="http://127.0.0.1:4723", max_length=300)
    use_llm: bool = True


class AndroidScriptUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    code: str | None = None
    review_status: SuiteReviewStatus | None = None


class AndroidScriptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    script_id: str
    project_id: str
    flow_id: str
    page_id: str
    name: str
    framework: AndroidFramework
    package_name: str
    activity_name: str
    code: str
    syntax_valid: bool
    static_passed: bool
    static_findings: list[str]
    security_passed: bool
    security_findings: list[str]
    review_status: SuiteReviewStatus
    provider_used: str
    version: int
    created_at: datetime
    updated_at: datetime


class AndroidExecuteRequest(BaseModel):
    mode: AndroidExecutionMode = AndroidExecutionMode.DRY_RUN
    device_serial: str = Field(default="", max_length=120)
    appium_server_url: str = Field(default="", max_length=300)
    timeout_seconds: int = Field(default=60, ge=5, le=300)
    collect_logcat: bool = True
    logcat_override: str = Field(default="")


class AndroidExecutionStepResult(BaseModel):
    node_id: str
    status: ExecutionStatus
    duration_ms: int = 0
    error_message: str = ""
    traceback: str = ""
    missing_locators: list[str] = Field(default_factory=list)


class AndroidLogEntry(BaseModel):
    timestamp: str = ""
    pid: str = ""
    tid: str = ""
    level: str = "I"
    tag: str = ""
    message: str = ""
    line_no: int = 0


class AndroidStabilityIssue(BaseModel):
    issue_type: AndroidStabilityType
    severity: RiskLevel
    fingerprint: str
    process_name: str = ""
    pid: str = ""
    thread_name: str = ""
    exception_or_signal: str = ""
    reason: str = ""
    top_frame: str = ""
    stack_trace: str = ""
    line_no: int = 0
    suggestion: str = ""


class AndroidLogAnalyzeRequest(BaseModel):
    title: str = Field(default="Android Logcat 日志分析", min_length=1, max_length=180)
    device_serial: str = Field(default="", max_length=120)
    package_filter: str = Field(default="", max_length=200)
    min_level: str = Field(default="V", pattern="^[VDIWEFA]$")
    tag_filter: str = Field(default="", max_length=120)
    keyword: str = Field(default="", max_length=120)
    logcat_content: str = Field(default="")
    capture_from_device: bool = False
    max_lines: int = Field(default=500, ge=20, le=10000)


class AndroidLogAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    analysis_id: str
    project_id: str
    device_serial: str
    title: str
    package_filter: str
    total_lines: int
    parsed_lines: int
    level_counts: dict[str, int]
    top_error_tags: dict[str, int]
    crash_count: int
    anr_count: int
    stability_issues: list[AndroidStabilityIssue]
    error_highlights: list[AndroidLogEntry]
    network_errors: list[str]
    permission_errors: list[str]
    summary: str
    recommendations: list[str]
    created_at: datetime


class AndroidFailureAnalysisRequest(BaseModel):
    execution_id: str | None = None
    error_log: str = Field(default="")
    logcat_content: str = Field(default="")
    page_xml: str = Field(default="")
    script_id: str | None = None
    page_id: str | None = None


class AndroidFailureAnalysisResult(BaseModel):
    execution_id: str | None = None
    category: AndroidFailureCategory
    severity: RiskLevel
    confidence: float = Field(ge=0.0, le=1.0)
    root_cause: str
    evidence: list[str]
    business_impact: str
    locator_diagnostics: list[str] = Field(default_factory=list)
    crash_anr_findings: list[AndroidStabilityIssue] = Field(default_factory=list)
    script_fix_suggestions: list[str] = Field(default_factory=list)
    dev_handoff_suggestions: list[str] = Field(default_factory=list)
    provider_used: str = "local-rule-engine"


class AndroidExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    execution_id: str
    project_id: str
    script_id: str
    device_serial: str
    framework: AndroidFramework
    mode: AndroidExecutionMode
    status: ExecutionStatus
    total_count: int
    passed_count: int
    failed_count: int
    error_count: int
    duration_ms: int
    stdout: str
    stderr: str
    logcat_snippet: str
    crash_count: int
    anr_count: int
    step_results: list[AndroidExecutionStepResult]
    ai_analysis: AndroidFailureAnalysisResult | None = None
    created_at: datetime
