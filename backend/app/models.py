"""Mô hình dữ liệu vật lý.

Ánh xạ từ mô hình khái niệm (D3, Bảng 2.2) và kiến trúc (D4, Bảng 2.2 – bảy kho logic):
  S1 Artifact Store  : Artifact, ArtifactVersion, Evidence
  S2 Domain Store    : User, Project, Goal, Milestone, Task, Criterion, Report, Claim, AtomicClaim, PlanVersion
  S3 Index Store     : ArtifactIndex (từ khóa + vector mô tả, pgvector)
  S4 Trace Graph     : TraceLink
  S5 State Store     : VerificationResult, State, StateSnapshot, Discrepancy, SignalRecord, Decision
  S6 Provenance/Event: ProvAgent, ProvActivity, ProvRelation, Event
  S7 Rule Repository : RiskPolicy
"""
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Index,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

TS = DateTime(timezone=True)


# ---------------------------------------------------------------- S2 Domain
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    role: Mapped[str] = mapped_column(String(20))  # supervisor | supervisee
    github_login: Mapped[str | None] = mapped_column(String(100))


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))  # người tạo và chịu trách nhiệm chính về đề tài
    start_date: Mapped[datetime] = mapped_column(TS)
    end_date: Mapped[datetime] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(TS)
    last_computed_at: Mapped[datetime | None] = mapped_column(TS)


class ProjectMember(Base):
    __tablename__ = "project_members"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))  # supervisor | supervisee


class PlanVersion(Base):
    """Phiên bản kế hoạch (Intake §2.3). plan = ảnh chụp JSON toàn bộ kế hoạch có hiệu lực."""
    __tablename__ = "plan_versions"
    __table_args__ = (UniqueConstraint("project_id", "version_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    plan: Mapped[dict] = mapped_column(JSONB)
    effective_from: Mapped[datetime] = mapped_column(TS)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, default="")
    # APPROVED: phiên bản đang có hiệu lực; SUPERSEDED: đã có phiên bản mới hơn thay thế.
    status: Mapped[str] = mapped_column(String(12), default="APPROVED", server_default="APPROVED")
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(TS)


class Goal(Base):
    __tablename__ = "goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer, default=1)


class Milestone(Base):
    __tablename__ = "milestones"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(Text)
    due_date: Mapped[datetime] = mapped_column(TS)
    start_date: Mapped[datetime | None] = mapped_column(TS)
    goal_ids: Mapped[list] = mapped_column(JSONB, default=list)  # R5 Milestone hướng tới Goal (1..*)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("milestones.id"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[datetime | None] = mapped_column(TS)
    start_date: Mapped[datetime | None] = mapped_column(TS)
    output_paths: Mapped[list] = mapped_column(JSONB, default=list)  # dùng cho LR3
    depends_on: Mapped[list] = mapped_column(JSONB, default=list)    # mã Task phụ thuộc (LLR-08.5)


class Criterion(Base):
    """Acceptance Criterion – thuộc đúng một Task, một Milestone hoặc một Goal (SC2; tiêu chí mục tiêu: GA1)."""
    __tablename__ = "criteria"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    verification_method: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("milestones.id"))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    check: Mapped[dict | None] = mapped_column(JSONB)  # phép kiểm có cấu trúc


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    period: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(TS)


class Claim(Base):
    __tablename__ = "claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)


class AtomicClaim(Base):
    __tablename__ = "atomic_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(20))  # progress | result
    reported_progress: Mapped[str | None] = mapped_column(String(20))  # bổ sung (Intake §3.4)


# ---------------------------------------------------------------- S1 Artifact
class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (UniqueConstraint("project_id", "source", "uri"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))   # Artifact Taxonomy (D3 Bảng 3.3)
    group: Mapped[str] = mapped_column(String(40))  # code | document | data | work | communication | presentation
    source: Mapped[str] = mapped_column(String(30))  # github | gdrive | upload | fixture
    uri: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS)


class ArtifactVersion(Base):
    __tablename__ = "artifact_versions"
    __table_args__ = (UniqueConstraint("artifact_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    artifact_id: Mapped[int] = mapped_column(ForeignKey("artifacts.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[str] = mapped_column(String(120))
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text, default="")
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    author_login: Mapped[str | None] = mapped_column(String(200))
    author_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    occurred_at: Mapped[datetime] = mapped_column(TS)   # thời điểm sự việc
    recorded_at: Mapped[datetime] = mapped_column(TS)   # thời điểm ghi nhận
    prev_version_id: Mapped[int | None] = mapped_column(ForeignKey("artifact_versions.id"))
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)


class Evidence(Base):
    """Evidence = nội dung + vị trí + phiên bản + provenance (D3 Bảng 3.5). Bất biến sau khi tạo."""
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    artifact_id: Mapped[int] = mapped_column(ForeignKey("artifacts.id"), index=True)
    artifact_version_id: Mapped[int] = mapped_column(ForeignKey("artifact_versions.id"))
    artifact_version: Mapped[str] = mapped_column(String(120))
    excerpt: Mapped[str] = mapped_column(Text)
    granularity: Mapped[str] = mapped_column(String(30))
    locator: Mapped[dict] = mapped_column(JSONB)
    content_hash: Mapped[str] = mapped_column(String(64))
    captured_at: Mapped[datetime] = mapped_column(TS)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)  # U6: cần trích lại
    stale_at: Mapped[datetime | None] = mapped_column(TS)


# ---------------------------------------------------------------- S3 Index
class ArtifactIndex(Base):
    __tablename__ = "artifact_index"
    artifact_version_id: Mapped[int] = mapped_column(ForeignKey("artifact_versions.id"), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    artifact_id: Mapped[int] = mapped_column(ForeignKey("artifacts.id"))
    terms: Mapped[dict] = mapped_column(JSONB)
    length: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    # chỉ so véc-tơ cùng embedding_model (llm/embed.py)
    embedding = mapped_column(Vector())
    embedding_model: Mapped[str] = mapped_column(String(60), server_default="hash-256")
    indexed_at: Mapped[datetime] = mapped_column(TS)


# ---------------------------------------------------------------- S4 Trace Graph
class TraceLink(Base):
    """Trace Link có kiểu, có căn cứ và có trạng thái (D4 Bảng 3.2; relates_to bổ sung theo tài liệu liên kết)."""
    __tablename__ = "trace_links"
    __table_args__ = (Index("ix_link_target", "target_type", "target_id"), Index("ix_link_source", "source_type", "source_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    link_type: Mapped[str] = mapped_column(String(20))  # reports_on|supports|refutes|satisfies|violates|relates_to
    source_type: Mapped[str] = mapped_column(String(20))  # evidence | atomic_claim
    source_id: Mapped[int] = mapped_column(Integer)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12))  # PROPOSED | CONFIRMED | REJECTED
    method: Mapped[str] = mapped_column(String(10))  # RULE | LLM | MANUAL
    rule_code: Mapped[str | None] = mapped_column(String(20))
    rationale: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    confidence_level: Mapped[str] = mapped_column(String(8), default="HIGH")
    needs_recheck: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS)
    created_by: Mapped[str] = mapped_column(String(60))
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(TS)
    closed_at: Mapped[datetime | None] = mapped_column(TS)  # liên kết bị thay thế (lịch sử, P5)
    prompt_version: Mapped[str | None] = mapped_column(String(40))


# ---------------------------------------------------------------- S5 State Store
class VerificationResult(Base):
    __tablename__ = "verification_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    atomic_claim_id: Mapped[int] = mapped_column(ForeignKey("atomic_claims.id"), index=True)
    verdict: Mapped[str] = mapped_column(String(14))  # SUPPORTED|REFUTED|INSUFFICIENT|CONFLICTING
    reason: Mapped[str | None] = mapped_column(String(20))  # NO_EVIDENCE | PARTIAL_SUPPORT
    confidence: Mapped[float] = mapped_column(Float)
    confidence_level: Mapped[str] = mapped_column(String(8))
    rationale: Mapped[str] = mapped_column(Text)
    supporting_evidence: Mapped[list] = mapped_column(JSONB, default=list)
    refuting_evidence: Mapped[list] = mapped_column(JSONB, default=list)
    covered_parts: Mapped[list] = mapped_column(JSONB, default=list)
    missing_parts: Mapped[list] = mapped_column(JSONB, default=list)
    sources_missing: Mapped[list] = mapped_column(JSONB, default=list)
    verified_at: Mapped[datetime] = mapped_column(TS)
    invalidated_at: Mapped[datetime | None] = mapped_column(TS)
    activity_id: Mapped[int | None] = mapped_column(Integer)


class State(Base):
    __tablename__ = "states"
    __table_args__ = (Index("ix_state_obj", "project_id", "object_type", "object_id", "perspective"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int] = mapped_column(Integer)
    perspective: Mapped[str] = mapped_column(String(2))  # ES | RS | OS
    progress: Mapped[str] = mapped_column(String(14))
    verification: Mapped[str | None] = mapped_column(String(14))
    verification_reason: Mapped[str | None] = mapped_column(String(20))
    review: Mapped[str | None] = mapped_column(String(10))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    review_note: Mapped[str | None] = mapped_column(Text)
    valid_from: Mapped[datetime] = mapped_column(TS)
    valid_to: Mapped[datetime | None] = mapped_column(TS)
    rule: Mapped[str] = mapped_column(String(60))     # quy tắc đã áp dụng (State Engine §2.2)
    inputs: Mapped[dict] = mapped_column(JSONB)       # đầu vào đã dùng
    note: Mapped[str | None] = mapped_column(Text)
    rule_version: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[int | None] = mapped_column(Integer)


class StateSnapshot(Base):
    __tablename__ = "state_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    taken_at: Mapped[datetime] = mapped_column(TS)
    trigger: Mapped[str] = mapped_column(String(30))  # report | milestone_due | periodic | on_demand
    plan_version_id: Mapped[int | None] = mapped_column(Integer)
    rule_version: Mapped[str] = mapped_column(String(20))
    state_ids: Mapped[list] = mapped_column(JSONB)
    discrepancy_ids: Mapped[list] = mapped_column(JSONB)
    note: Mapped[str] = mapped_column(Text, default="")


class Discrepancy(Base):
    __tablename__ = "discrepancies"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int] = mapped_column(Integer)
    pair: Mapped[str] = mapped_column(String(6))  # ES-RS | ES-OS | RS-OS
    result: Mapped[str] = mapped_column(String(14))
    state_a_id: Mapped[int] = mapped_column(Integer)
    state_b_id: Mapped[int] = mapped_column(Integer)
    valid_from: Mapped[datetime] = mapped_column(TS)
    valid_to: Mapped[datetime | None] = mapped_column(TS)


class SignalRecord(Base):
    """Phát hiện (giao diện gọi là “phát hiện”) + gói đề xuất truy vết được (D4 Bảng 5.4).

    Chỉ được tạo khi tín hiệu của đối tượng khớp một quy tắc trong RiskPolicy, nên risk_flag luôn có giá trị;
    tín hiệu chưa gắn cờ chỉ tồn tại trong bộ nhớ (state_analyzer.analyze_signals). severity = info không phải rủi ro."""
    __tablename__ = "signal_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int] = mapped_column(Integer)
    risk_flag: Mapped[str] = mapped_column(String(10))  # mã quy tắc đã khớp: MR1–MR17
    rule_version: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(Text)
    suggested_action: Mapped[str] = mapped_column(Text)
    package: Mapped[dict] = mapped_column(JSONB)
    basis_key: Mapped[str] = mapped_column(String(200))
    llm_interpretation: Mapped[str | None] = mapped_column(Text)
    review_state: Mapped[str] = mapped_column(String(10), default="PENDING")
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(TS)
    raised_at: Mapped[datetime] = mapped_column(TS)
    resolved_at: Mapped[datetime | None] = mapped_column(TS)


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    signal_record_id: Mapped[int | None] = mapped_column(ForeignKey("signal_records.id"))
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(30))  # ACCEPT | REQUEST_EVIDENCE | ADJUST_PLAN | DISCUSS | DISMISS
    note: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime] = mapped_column(TS)


# ---------------------------------------------------------------- S6 Provenance & Event Log
class ProvAgent(Base):
    __tablename__ = "prov_agents"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # person | software | llm
    name: Mapped[str] = mapped_column(String(200), unique=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ProvActivity(Base):
    __tablename__ = "prov_activities"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    type: Mapped[str] = mapped_column(String(60))
    component: Mapped[str] = mapped_column(String(10))
    agent_id: Mapped[int] = mapped_column(ForeignKey("prov_agents.id"))
    on_behalf_of: Mapped[int | None] = mapped_column(ForeignKey("prov_agents.id"))
    plan: Mapped[str | None] = mapped_column(String(100))  # hadPlan: phiên bản quy tắc / prompt
    started_at: Mapped[datetime] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS)
    attrs: Mapped[dict] = mapped_column(JSONB, default=dict)


class ProvRelation(Base):
    __tablename__ = "prov_relations"
    __table_args__ = (Index("ix_prov_subj", "subject_type", "subject_id"), Index("ix_prov_obj", "object_type", "object_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    relation: Mapped[str] = mapped_column(String(30))
    subject_type: Mapped[str] = mapped_column(String(30))
    subject_id: Mapped[int] = mapped_column(Integer)
    object_type: Mapped[str] = mapped_column(String(30))
    object_id: Mapped[int] = mapped_column(Integer)
    bundle: Mapped[str] = mapped_column(String(12), default="observed")  # declared | observed | reviewed
    recorded_at: Mapped[datetime] = mapped_column(TS)


class Event(Base):
    """Nhật ký sự kiện chỉ ghi thêm với hai trục thời gian (D4 Bảng 4.4, 4.5)."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    occurred_at: Mapped[datetime] = mapped_column(TS)
    recorded_at: Mapped[datetime] = mapped_column(TS)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    activity_id: Mapped[int | None] = mapped_column(Integer)
    caused_by: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------- S7 Rule Repository
class RiskPolicy(Base):
    """Bảng quyết định có phiên bản: điều kiện trên tín hiệu -> risk_flag, mức độ, hành động đề xuất."""
    __tablename__ = "risk_policies"
    __table_args__ = (UniqueConstraint("kind", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # monitoring | state | prompt
    version: Mapped[str] = mapped_column(String(20))
    content: Mapped[dict] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(TS)


class SourceConnection(Base):
    __tablename__ = "source_connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # github | gdrive | upload | fixture
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="CONNECTED")  # CONNECTED | ERROR | NOT_CONFIGURED
    cursor: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_sync_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- S2 Domain: hợp nhất thực thể (LLR-02.7)
class EntityAlias(Base):
    """Một cách gọi khác của đối tượng kế hoạch, dùng để nhận ra cùng một Goal/Milestone/Task/Criterion
    khi nó được nhắc tới ở các nguồn khác nhau (đề cương, issue, biên bản họp, báo cáo) mà không ghi mã.

    source: plan (sinh từ tên trong kế hoạch) | proposal (từ đề cương) | link (từ liên kết đã xác nhận) | manual
    status: CONFIRMED được dùng để giải tên; PROPOSED chờ người xác nhận; REJECTED bị loại.
    """
    __tablename__ = "entity_aliases"
    __table_args__ = (UniqueConstraint("project_id", "object_type", "object_id", "alias_norm", name="uq_alias_object"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int] = mapped_column(Integer)
    alias: Mapped[str] = mapped_column(Text)
    alias_norm: Mapped[str] = mapped_column(Text, index=True)
    source: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(10), default="RULE")  # RULE | LLM | MANUAL
    status: Mapped[str] = mapped_column(String(10), default="CONFIRMED")
    created_at: Mapped[datetime] = mapped_column(TS)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text)
