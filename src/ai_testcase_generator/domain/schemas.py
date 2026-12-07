"""Pydantic v2 domain and API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ai_testcase_generator.domain.enums import (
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
