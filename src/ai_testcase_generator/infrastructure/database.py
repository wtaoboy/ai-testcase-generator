"""SQLAlchemy 2.0 database engine, session management, and ORM models."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from ai_testcase_generator.config import Settings, get_settings


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8].upper()}"


class Base(DeclarativeBase):
    pass


class ProjectORM(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("PRJ"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ai_model: Mapped[str] = mapped_column(String(100), default="local-rule-engine", nullable=False)
    tech_stack: Mapped[str] = mapped_column(String(100), default="Python + pytest", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    requirements: Mapped[list[RequirementORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    test_points: Mapped[list[TestPointORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    test_cases: Mapped[list[TestCaseORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    test_suites: Mapped[list[TestSuiteORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    executions: Mapped[list[TestExecutionORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    repair_records: Mapped[list[RepairRecordORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    mutation_tasks: Mapped[list[MutationTaskORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_devices: Mapped[list[AndroidDeviceORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_pages: Mapped[list[AndroidPageSnapshotORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_flows: Mapped[list[AndroidUIFlowORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_scripts: Mapped[list[AndroidScriptORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_executions: Mapped[list[AndroidExecutionORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    android_log_analyses: Mapped[list[AndroidLogAnalysisORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    operation_logs: Mapped[list[OperationLogORM]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class RequirementORM(Base):
    __tablename__ = "requirements"

    requirement_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("REQ")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    module: Mapped[str] = mapped_column(String(100), default="核心模块", nullable=False)
    preconditions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    business_rules: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    constraints: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    ambiguities: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="P1", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    source_file: Mapped[str] = mapped_column(String(255), default="manual", nullable=False)
    source_location: Mapped[str] = mapped_column(String(255), default="手动录入", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="requirements")
    test_points: Mapped[list[TestPointORM]] = relationship(
        back_populates="requirement", cascade="all, delete-orphan"
    )
    test_cases: Mapped[list[TestCaseORM]] = relationship(
        back_populates="requirement", cascade="all, delete-orphan"
    )


class TestPointORM(Base):
    __tablename__ = "test_points"

    test_point_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("TP")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("requirements.requirement_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    module: Mapped[str] = mapped_column(String(100), default="核心模块", nullable=False)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    design_method: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="P1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="test_points")
    requirement: Mapped[RequirementORM] = relationship(back_populates="test_points")
    test_cases: Mapped[list[TestCaseORM]] = relationship(back_populates="test_point")


class TestCaseORM(Base):
    __tablename__ = "test_cases"

    case_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("TC"))
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("requirements.requirement_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_point_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("test_points.test_point_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    module: Mapped[str] = mapped_column(String(100), default="核心模块", nullable=False)
    case_type: Mapped[str] = mapped_column(String(32), default="正常", nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="P1", nullable=False)
    preconditions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    test_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    steps: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    expected_result: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    automation_status: Mapped[str] = mapped_column(String(32), default="适合自动化", nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="Draft", nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="ai-local", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="test_cases")
    requirement: Mapped[RequirementORM] = relationship(back_populates="test_cases")
    test_point: Mapped[TestPointORM | None] = relationship(back_populates="test_cases")


class TestSuiteORM(Base):
    """Persisted automation test suite with static/security checks and review status."""

    __tablename__ = "test_suites"

    suite_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("SUITE")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    framework: Mapped[str] = mapped_column(String(64), default="pytest", nullable=False)
    codegen_mode: Mapped[str] = mapped_column(String(32), default="api_real", nullable=False)
    target_base_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    target_module_name: Mapped[str] = mapped_column(
        String(80), default="target_module", nullable=False
    )
    target_source_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    api_spec: Mapped[str] = mapped_column(Text, default="", nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    test_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    case_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    case_mappings: Mapped[dict[str, dict[str, str]]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    syntax_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    static_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    static_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    security_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    security_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="Draft", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="test_suites")
    executions: Mapped[list[TestExecutionORM]] = relationship(
        back_populates="suite", cascade="all, delete-orphan"
    )
    repair_records: Mapped[list[RepairRecordORM]] = relationship(
        back_populates="suite", cascade="all, delete-orphan"
    )


class TestExecutionORM(Base):
    """Persisted automated test execution task."""

    __tablename__ = "test_executions"

    execution_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("EXEC")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    suite_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("test_suites.suite_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scope: Mapped[str] = mapped_column(String(32), default="all", nullable=False)
    scope_filter: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Passed", nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stdout: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stderr: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="executions")
    suite: Mapped[TestSuiteORM] = relationship(back_populates="executions")
    items: Mapped[list[TestExecutionItemORM]] = relationship(
        back_populates="execution", cascade="all, delete-orphan"
    )


class TestExecutionItemORM(Base):
    """Per-test-case execution result linked back to Case -> TestPoint -> Requirement."""

    __tablename__ = "test_execution_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ITEM"))
    execution_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("test_executions.execution_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    node_id: Mapped[str] = mapped_column(String(255), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    requirement_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    test_point_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    module: Mapped[str] = mapped_column(String(100), default="核心模块", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Passed", nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_assertion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    traceback: Mapped[str] = mapped_column(Text, default="", nullable=False)

    execution: Mapped[TestExecutionORM] = relationship(back_populates="items")


class RepairRecordORM(Base):
    """Auditable AI repair proposal and controlled application record."""

    __tablename__ = "repair_records"

    repair_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("REP")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    suite_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("test_suites.suite_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    execution_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("test_executions.execution_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_case_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    business_impact: Mapped[str] = mapped_column(Text, default="", nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    before_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    after_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    diff_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    guard_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    guard_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rerun_execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    provider_used: Mapped[str] = mapped_column(
        String(100), default="local-rule-engine", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="repair_records")
    suite: Mapped[TestSuiteORM] = relationship(back_populates="repair_records")


class MutationTaskORM(Base):
    """v0.9.0 Mutation testing task and aggregated report metrics."""

    __tablename__ = "mutation_tasks"

    task_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("MUT")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    suite_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("test_suites.suite_id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    target_module_name: Mapped[str] = mapped_column(
        String(80), default="target_module", nullable=False
    )
    target_code: Mapped[str] = mapped_column(Text, nullable=False)
    test_code: Mapped[str] = mapped_column(Text, nullable=False)
    total_mutants: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_mutants: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    killed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    survived_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    timeout_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    not_covered_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    excluded_reasons: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    mutation_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    baseline_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recommendations: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="mutation_tasks")
    mutants: Mapped[list[MutantResultORM]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class MutantResultORM(Base):
    """Per-mutant execution outcome and test improvement recommendation."""

    __tablename__ = "mutant_results"

    mutant_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("MNT")
    )
    task_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("mutation_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    operator: Mapped[str] = mapped_column(String(64), nullable=False)
    lineno: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    original_snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    mutated_snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    diff_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    killed_by: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    related_case_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    exclude_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, default="", nullable=False)

    task: Mapped[MutationTaskORM] = relationship(back_populates="mutants")


class AndroidDeviceORM(Base):
    """v1.1.0 ADB managed Android device record."""

    __tablename__ = "android_devices"

    device_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("DEV")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    serial: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    alias: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    brand: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    android_version: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    api_level: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    resolution: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    battery_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_package: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    current_activity: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="offline", nullable=False)
    is_emulator: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_devices")


class AndroidPageSnapshotORM(Base):
    """v1.1.0 Parsed Android UI hierarchy XML snapshot."""

    __tablename__ = "android_page_snapshots"

    page_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("APG")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_serial: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    page_name: Mapped[str] = mapped_column(String(150), nullable=False)
    package_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    activity_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    xml_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    total_nodes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    interactive_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    elements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    accessibility_warnings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    page_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_pages")
    flows: Mapped[list[AndroidUIFlowORM]] = relationship(
        back_populates="page", cascade="all, delete-orphan"
    )


class AndroidUIFlowORM(Base):
    """v1.1.0 Structured Android UI test step design flow."""

    __tablename__ = "android_ui_flows"

    flow_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("AFLOW")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("android_page_snapshots.page_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requirement_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    case_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    scenario_goal: Mapped[str] = mapped_column(Text, default="", nullable=False)
    package_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    activity_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    preconditions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    expected_outcome: Mapped[str] = mapped_column(Text, default="", nullable=False)
    provider_used: Mapped[str] = mapped_column(
        String(100), default="local-rule-engine", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_flows")
    page: Mapped[AndroidPageSnapshotORM] = relationship(back_populates="flows")
    scripts: Mapped[list[AndroidScriptORM]] = relationship(
        back_populates="flow", cascade="all, delete-orphan"
    )


class AndroidScriptORM(Base):
    """v1.1.0 Generated Appium / UIAutomator2 automation test script."""

    __tablename__ = "android_scripts"

    script_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("ASCR")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    flow_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("android_ui_flows.flow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    framework: Mapped[str] = mapped_column(
        String(64), default="appium_uiautomator2", nullable=False
    )
    package_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    activity_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    syntax_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    static_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    static_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    security_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    security_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="Draft", nullable=False)
    provider_used: Mapped[str] = mapped_column(
        String(100), default="local-rule-engine", nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_scripts")
    flow: Mapped[AndroidUIFlowORM] = relationship(back_populates="scripts")
    executions: Mapped[list[AndroidExecutionORM]] = relationship(
        back_populates="script", cascade="all, delete-orphan"
    )


class AndroidExecutionORM(Base):
    """v1.1.0 Android UI automation execution result with logcat & AI failure analysis."""

    __tablename__ = "android_executions"

    execution_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("AEXEC")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    script_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("android_scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_serial: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    framework: Mapped[str] = mapped_column(
        String(64), default="appium_uiautomator2", nullable=False
    )
    mode: Mapped[str] = mapped_column(String(32), default="dry_run", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Passed", nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stdout: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stderr: Mapped[str] = mapped_column(Text, default="", nullable=False)
    logcat_snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    crash_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    anr_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    step_results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    ai_analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_executions")
    script: Mapped[AndroidScriptORM] = relationship(back_populates="executions")


class AndroidLogAnalysisORM(Base):
    """v1.1.0 Android Logcat, Crash, and ANR analysis report."""

    __tablename__ = "android_log_analyses"

    analysis_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: new_id("ALOG")
    )
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_serial: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    package_filter: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    total_lines: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    parsed_lines: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    level_counts: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    top_error_tags: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    crash_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    anr_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stability_issues: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    error_highlights: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    network_errors: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    permission_errors: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recommendations: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="android_log_analyses")


class OperationLogORM(Base):
    __tablename__ = "operation_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("LOG"))
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    project: Mapped[ProjectORM] = relationship(back_populates="operation_logs")


class DatabaseManager:
    """Manages SQLAlchemy engine and session factory."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        connect_args: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine: Engine = create_engine(database_url, connect_args=connect_args, future=True)
        if database_url.startswith("sqlite"):

            @event.listens_for(self.engine, "connect")
            def _enable_sqlite_fk(dbapi_connection: Any, _connection_record: Any) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def create_all(self) -> None:
        Base.metadata.create_all(bind=self.engine)
        self._ensure_suite_columns()

    def _ensure_suite_columns(self) -> None:
        """Non-destructive SQLite schema migration for existing local databases."""
        insp = inspect(self.engine)
        if not insp.has_table("test_suites"):
            return
        existing = {col["name"] for col in insp.get_columns("test_suites")}
        additions = {
            "codegen_mode": "VARCHAR(32) NOT NULL DEFAULT 'api_real'",
            "target_base_url": "VARCHAR(300) NOT NULL DEFAULT ''",
            "target_module_name": "VARCHAR(80) NOT NULL DEFAULT 'target_module'",
            "target_source_code": "TEXT NOT NULL DEFAULT ''",
            "api_spec": "TEXT NOT NULL DEFAULT ''",
        }
        with self.engine.begin() as conn:
            for col_name, col_def in additions.items():
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE test_suites ADD COLUMN {col_name} {col_def}"))

    def session(self) -> Session:
        return self.session_factory()


_db_manager: DatabaseManager | None = None


def init_db(settings: Settings | None = None) -> DatabaseManager:
    global _db_manager
    cfg = settings or get_settings()
    cfg.ensure_directories()
    _db_manager = DatabaseManager(cfg.database_url)
    _db_manager.create_all()
    return _db_manager


def get_db_manager() -> DatabaseManager:
    global _db_manager
    if _db_manager is None:
        _db_manager = init_db()
    return _db_manager


def get_db_session() -> Generator[Session, None, None]:
    db = get_db_manager().session()
    try:
        yield db
    finally:
        db.close()
