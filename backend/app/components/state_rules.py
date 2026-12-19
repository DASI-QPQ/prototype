"""C7 – State Builder, phần quy tắc thuần (xác định, không gọi LLM, không đọc CSDL).

Hiện thực nguyên văn các quy tắc của mô hình khái niệm (D3 Chương 5, 6) và tài liệu State Engine:
  ES1–ES6 (Bảng 5.1), RS1–RS7 (Bảng 5.2) + CR1, OS1–OS4 (Bảng 5.4) + CR2, CR3,
  AG1–AG4 (Bảng 5.6), VG1–VG4 (Bảng 5.7), so sánh cặp (Bảng 6.2).
Bổ sung GA1–GA2 (góp ý GVHD 12/2026): hoàn thành mọi công việc chưa đồng nghĩa với đạt mục tiêu.
  GA1 Goal có tiêu chí cấp mục tiêu: OS tổng hợp từ Milestone *và* các tiêu chí đó (AG/VG), nên chỉ COMPLETED
      khi tiêu chí mục tiêu được xác lập; tiêu chí bị bác bỏ giữ Goal ở mức bị bác bỏ.
  GA2 Goal không có tiêu chí: khi mọi Milestone COMPLETED, OS dừng ở IN_PROGRESS, INSUFFICIENT với lý do
      GOAL_NOT_ASSESSED – kế hoạch đã xong, mức đạt mục tiêu do GVHD đánh giá.
Mỗi giá trị trạng thái mang theo mã quy tắc đã áp dụng và các đầu vào đã dùng (SE5).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

RULE_VERSION = "state-v2"

NOT_STARTED, IN_PROGRESS, COMPLETED, UNKNOWN = "NOT_STARTED", "IN_PROGRESS", "COMPLETED", "UNKNOWN"
SUPPORTED, REFUTED, INSUFFICIENT, CONFLICTING = "SUPPORTED", "REFUTED", "INSUFFICIENT", "CONFLICTING"
NO_EVIDENCE, PARTIAL_SUPPORT, GOAL_NOT_ASSESSED = "NO_EVIDENCE", "PARTIAL_SUPPORT", "GOAL_NOT_ASSESSED"
ORDER = {NOT_STARTED: 0, IN_PROGRESS: 1, COMPLETED: 2}
PAIRS = (("ES", "RS"), ("ES", "OS"), ("RS", "OS"))

Key = tuple[str, int]  # (object_type, object_id)


def _dt(v) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(v)


# ------------------------------------------------------------------ kế hoạch
@dataclass
class PlanView:
    """Kế hoạch có hiệu lực tại t, dựng từ ảnh chụp JSON của PlanVersion."""
    project: dict
    goals: list[dict]
    milestones: list[dict]
    tasks: list[dict]
    criteria: list[dict]
    version_no: int = 0

    @classmethod
    def from_json(cls, plan: dict, version_no: int = 0) -> "PlanView":
        p = dict(plan["project"])
        p["start"], p["end"] = _dt(p["start"]), _dt(p["end"])
        ms = [{**x, "due": _dt(x.get("due")), "start": _dt(x.get("start"))} for x in plan.get("milestones", [])]
        ts = [{**x, "due": _dt(x.get("due")), "start": _dt(x.get("start"))} for x in plan.get("tasks", [])]
        return cls(p, list(plan.get("goals", [])), ms, ts, list(plan.get("criteria", [])), version_no)

    def keys(self) -> list[Key]:
        """Thứ tự tính từ dưới lên: Criterion → Task → Milestone → Goal → Project."""
        return ([("criterion", c["id"]) for c in self.criteria] + [("task", t["id"]) for t in self.tasks]
                + [("milestone", x["id"]) for x in self.milestones] + [("goal", g["id"]) for g in self.goals]
                + [("project", self.project["id"])])

    def get(self, key: Key) -> dict:
        t, i = key
        coll = {"criterion": self.criteria, "task": self.tasks, "milestone": self.milestones, "goal": self.goals}
        if t == "project":
            return self.project
        return next(x for x in coll[t] if x["id"] == i)

    def children(self, key: Key) -> list[Key]:
        """Đồ thị phụ thuộc (State Engine Bảng 2.3; D3 Bảng 5.5)."""
        t, i = key
        if t == "task":
            return [("criterion", c["id"]) for c in self.criteria if c.get("task_id") == i]
        if t == "milestone":
            return ([("task", x["id"]) for x in self.tasks if x.get("milestone_id") == i]
                    + [("criterion", c["id"]) for c in self.criteria if c.get("milestone_id") == i])
        if t == "goal":
            return self.goal_milestones(i) + self.goal_criteria(i)
        if t == "project":
            return [("goal", g["id"]) for g in self.goals]
        return []

    def goal_milestones(self, goal_id: int) -> list[Key]:
        return [("milestone", x["id"]) for x in self.milestones if goal_id in (x.get("goal_ids") or [])]

    def goal_criteria(self, goal_id: int) -> list[Key]:
        return [("criterion", c["id"]) for c in self.criteria if c.get("goal_id") == goal_id]

    def plan_children(self, key: Key) -> list[Key]:
        """Con dùng để tổng hợp ES/RS: với Goal chỉ là Milestone (tiêu chí mục tiêu không phải một phần kế hoạch
        để làm, mà là thước đo kết quả; chỉ dùng cho OS theo GA1)."""
        return self.goal_milestones(key[1]) if key[0] == "goal" else self.children(key)

    def parents(self, key: Key) -> list[Key]:
        """Ngược của children: đối tượng cấp trên nhận giá trị tổng hợp từ key."""
        return [k for k in self.keys() if key in self.children(k)]

    def label(self, key: Key) -> str:
        o = self.get(key)
        if key[0] == "project":
            return o.get("title", "Project")
        return f"{o.get('code', '')} {o.get('name') or o.get('title') or o.get('description', '')}".strip()

    # ---- ES: hạn và thời điểm dự kiến bắt đầu
    def _prev_milestone_due(self, ms: dict) -> datetime | None:
        earlier = [x["due"] for x in self.milestones if x["due"] and ms["due"] and x["due"] < ms["due"]]
        return max(earlier) if earlier else None

    def dates(self, key: Key) -> tuple[datetime, datetime, list[str]]:
        """Trả (start, due, các quy tắc ES4/ES5 đã dùng)."""
        t, _ = key
        o = self.get(key)
        P = self.project
        if t == "project":
            return P["start"], P["end"], []
        if t == "milestone":
            start = o.get("start") or self._prev_milestone_due(o) or P["start"]
            return start, o["due"], []
        if t == "task":
            rules = []
            ms = next((x for x in self.milestones if x["id"] == o.get("milestone_id")), None)
            due = o.get("due")
            if due is None:
                rules.append("ES5")
                due = ms["due"] if ms else P["end"]
            start = o.get("start")
            if start is None:
                start = (self.dates(("milestone", ms["id"]))[0] if ms else P["start"])
            return start, due, rules
        if t == "goal":  # khoảng thời gian của các Milestone hướng tới Goal
            spans = [self.dates(k) for k in self.goal_milestones(o["id"])]
            if not spans:
                return P["start"], P["end"], []
            return min(s for s, _, _ in spans), max(d for _, d, _ in spans), []
        if t == "criterion":
            owner = (("task", o["task_id"]) if o.get("task_id") else ("milestone", o["milestone_id"])
                     if o.get("milestone_id") else ("goal", o["goal_id"]))
            s, d, r = self.dates(owner)
            return s, d, ["ES4"] + r
        raise ValueError(key)


# ------------------------------------------------------------------ dữ kiện đầu vào
@dataclass
class ClaimFact:
    atomic_claim_id: int
    report_id: int
    submitted_at: datetime
    target: Key
    progress: str | None


@dataclass
class LinkFact:
    """Trace Link CONFIRMED, không cần kiểm tra lại, Evidence còn phù hợp (D3 Bảng 6.6)."""
    link_id: int
    link_type: str  # satisfies | violates | relates_to
    evidence_id: int
    target: Key
    captured_at: datetime


@dataclass
class VerifFact:
    id: int
    atomic_claim_id: int
    verdict: str
    reason: str | None
    verified_at: datetime


@dataclass
class SV:
    """Một giá trị State (chưa lưu)."""
    progress: str
    verification: str | None = None
    reason: str | None = None
    rule: str = ""
    inputs: dict = field(default_factory=dict)
    note: str | None = None

    def signature(self) -> tuple:
        return (self.progress, self.verification, self.reason)


# ------------------------------------------------------------------ tổng hợp
def agg_progress(values: list[str]) -> tuple[str, str]:
    if not values:
        return UNKNOWN, "AG4"
    if all(v == COMPLETED for v in values):
        return COMPLETED, "AG1"
    if all(v == NOT_STARTED for v in values):
        return NOT_STARTED, "AG2"
    if any(v in (IN_PROGRESS, COMPLETED) for v in values):
        return IN_PROGRESS, "AG3"
    return UNKNOWN, "AG4"


def agg_verification(children: list[SV]) -> tuple[str, str, str | None]:
    vs = [c.verification for c in children]
    if not vs:
        return INSUFFICIENT, "VG3", NO_EVIDENCE
    if CONFLICTING in vs:
        return CONFLICTING, "VG1", None
    if REFUTED in vs:
        return REFUTED, "VG2", None
    if INSUFFICIENT in vs:
        ins = [c for c in children if c.verification == INSUFFICIENT]
        if all(c.reason == GOAL_NOT_ASSESSED for c in ins):  # GA2 giữ nguyên lý do khi tổng hợp lên Project
            return INSUFFICIENT, "VG3", GOAL_NOT_ASSESSED
        partial = any(c.verification == SUPPORTED or c.progress == COMPLETED
                      or c.reason in (PARTIAL_SUPPORT, GOAL_NOT_ASSESSED) for c in children)
        return INSUFFICIENT, "VG3", PARTIAL_SUPPORT if partial else NO_EVIDENCE
    return SUPPORTED, "VG4", None


def compare(a: str, b: str) -> str:
    """Bảng 6.2: so sánh cặp ⟨A, B⟩ trên Progress State."""
    if a == UNKNOWN or b == UNKNOWN:
        return "UNDETERMINED"
    if ORDER[a] == ORDER[b]:
        return "CONSISTENT"
    return "BEHIND" if ORDER[b] < ORDER[a] else "AHEAD"


# ------------------------------------------------------------------ tính trạng thái
def compute_states(plan: PlanView, t: datetime, claims: list[ClaimFact], links: list[LinkFact],
                   verifs: list[VerifFact]) -> dict[Key, dict[str, SV]]:
    idx = index_facts(t, claims, links, verifs)
    out: dict[Key, dict[str, SV]] = {}
    for key in plan.keys():
        out[key] = compute_key(plan, key, t, idx, out)
    return out


def compute_key(plan: PlanView, key: Key, t: datetime, idx: tuple, done: dict) -> dict[str, SV]:
    """Ba góc nhìn của một đối tượng; `done` phải có sẵn giá trị của các đối tượng con."""
    claims_by_target, links_by_target, latest_v = idx
    return {
        "ES": build_es(plan, key, t, done),
        "RS": build_rs(plan, key, claims_by_target, done),
        "OS": build_os(plan, key, claims_by_target, links_by_target, latest_v, done),
    }


def index_facts(t: datetime, claims: list[ClaimFact], links: list[LinkFact], verifs: list[VerifFact]) -> tuple:
    claims = [c for c in claims if c.submitted_at <= t]
    links = [lk for lk in links if lk.captured_at <= t]
    verifs = [v for v in verifs if v.verified_at <= t]
    # Verification Result hiện hành của mỗi Atomic Claim tại t (kết quả cũ bị thay thế)
    latest_v: dict[int, VerifFact] = {}
    for v in sorted(verifs, key=lambda v: (v.verified_at, v.id)):
        latest_v[v.atomic_claim_id] = v
    claims_by_target: dict[Key, list[ClaimFact]] = {}
    for c in claims:
        claims_by_target.setdefault(c.target, []).append(c)
    links_by_target: dict[Key, list[LinkFact]] = {}
    for lk in links:
        links_by_target.setdefault(lk.target, []).append(lk)
    return claims_by_target, links_by_target, latest_v


def build_es(plan: PlanView, key: Key, t: datetime, done: dict) -> SV:
    if key[0] in ("goal", "project"):
        ch = plan.plan_children(key)
        if ch:
            p, r = agg_progress([done[c]["ES"].progress for c in ch])
            return SV(p, rule=f"ES6+{r}", inputs={"plan_version": plan.version_no, "children": [list(c) for c in ch]})
    start, due, extra = plan.dates(key)
    if t >= due:
        p, r = COMPLETED, "ES1"
    elif t >= start:
        p, r = IN_PROGRESS, "ES2"
    else:
        p, r = NOT_STARTED, "ES3"
    rule = "+".join([r] + extra)
    return SV(p, rule=rule, inputs={"plan_version": plan.version_no, "start": start.isoformat(), "due": due.isoformat()})


def build_rs(plan: PlanView, key: Key, claims_by_target: dict, done: dict) -> SV:
    # Trực tiếp: Report gần nhất có Atomic Claim nói tới x (RS1, RS6)
    direct = [c for c in claims_by_target.get(key, []) if c.progress]
    d_val, d_rule, d_note, d_claims = None, None, None, []
    if direct:
        last = max(direct, key=lambda c: (c.submitted_at, c.report_id))
        in_rep = [c for c in direct if c.report_id == last.report_id]
        levels = {c.progress for c in in_rep}
        d_claims = [c.atomic_claim_id for c in in_rep]
        if len(levels) > 1:
            d_val = min(levels, key=lambda v: ORDER[v])
            d_rule, d_note = "RS5", "Báo cáo không thống nhất: nhiều mức tiến triển cho cùng đối tượng"
        else:
            d_val = levels.pop()
            d_rule = {COMPLETED: "RS2", IN_PROGRESS: "RS3", NOT_STARTED: "RS4"}[d_val]
    ch = plan.plan_children(key)
    c_val, c_rule = None, None
    if ch:
        v, r = agg_progress([done[c]["RS"].progress for c in ch])
        if v != UNKNOWN:
            c_val, c_rule = v, r
    inputs = {"report_id": last.report_id if direct else None, "atomic_claims": d_claims,
              "children": [list(c) for c in ch] if c_val else []}
    if d_val and not c_val:
        return SV(d_val, rule=d_rule + ("+CR1a" if ch else ""), inputs=inputs, note=d_note)
    if c_val and not d_val:
        return SV(c_val, rule=f"CR1b+{c_rule}", inputs=inputs)
    if d_val and c_val:
        if d_val == c_val:
            return SV(d_val, rule=f"CR1c+{d_rule}", inputs=inputs, note=d_note)
        low = min(d_val, c_val, key=lambda v: ORDER[v])
        return SV(low, rule="CR1d", inputs=inputs,
                  note="Báo cáo không thống nhất giữa nhận định trực tiếp và nhận định về cấp dưới")
    return SV(UNKNOWN, rule="RS7", inputs=inputs)


def _leaf_os(support: list, refute: list, work_evidence: bool) -> tuple[str, str, str | None, str]:
    if support and not refute:
        return COMPLETED, SUPPORTED, None, "OS1"
    if refute and not support:
        return (IN_PROGRESS if work_evidence else UNKNOWN), REFUTED, None, "OS2"
    if support and refute:
        return UNKNOWN, CONFLICTING, None, "OS3"
    return UNKNOWN, INSUFFICIENT, NO_EVIDENCE, "OS4"


def build_os(plan: PlanView, key: Key, claims_by_target: dict, links_by_target: dict,
        latest_v: dict[int, VerifFact], done: dict) -> SV:
    t, i = key
    if t == "criterion":
        lks = links_by_target.get(key, [])
        sup = [("link", lk.link_id) for lk in lks if lk.link_type == "satisfies"]
        ref = [("link", lk.link_id) for lk in lks if lk.link_type == "violates"]
        for c in claims_by_target.get(key, []):
            v = latest_v.get(c.atomic_claim_id)
            if v and v.verdict in (SUPPORTED, CONFLICTING):
                sup.append(("verification", v.id))
            if v and v.verdict in (REFUTED, CONFLICTING):
                ref.append(("verification", v.id))
        crit = plan.get(key)
        owner_task = ("task", crit["task_id"]) if crit.get("task_id") else None
        work = any(k == "link" for k, _ in ref) or bool(
            owner_task and any(lk.link_type == "relates_to" for lk in links_by_target.get(owner_task, [])))
        p, v, reason, rule = _leaf_os(sup, ref, work)
        return SV(p, v, reason, rule, inputs=_basis_inputs(sup, ref))

    ch = plan.children(key)
    if t == "task":
        relates = [lk.link_id for lk in links_by_target.get(key, []) if lk.link_type == "relates_to"]
        if ch:  # CR2: tiêu chí là định nghĩa của hoàn thành
            p, pr = agg_progress([done[c]["OS"].progress for c in ch])
            v, vr, reason = agg_verification([done[c]["OS"] for c in ch])
            sv = SV(p, v, reason, f"CR2+{pr}+{vr}", inputs={"children": [list(c) for c in ch]})
        else:  # Task không có tiêu chí: OS1–OS4 trên Verification Result của nhận định gắn trực tiếp
            sup, ref = [], []
            reason_override = None
            for c in claims_by_target.get(key, []):
                v = latest_v.get(c.atomic_claim_id)
                if not v:
                    continue
                if v.verdict in (SUPPORTED, CONFLICTING):
                    sup.append(("verification", v.id))
                if v.verdict in (REFUTED, CONFLICTING):
                    ref.append(("verification", v.id))
                if v.verdict == INSUFFICIENT and v.reason == PARTIAL_SUPPORT:
                    reason_override = PARTIAL_SUPPORT
            p, v, reason, rule = _leaf_os(sup, ref, bool(relates))
            if v == INSUFFICIENT and reason_override:
                reason = reason_override
            sv = SV(p, v, reason, rule, inputs=_basis_inputs(sup, ref))
        if sv.progress == UNKNOWN and relates:  # CR3: có sản phẩm thuộc công việc -> đang thực hiện
            sv.progress = IN_PROGRESS
            if sv.verification == INSUFFICIENT:
                sv.reason = sv.reason or NO_EVIDENCE
            sv.rule += "+CR3"
            sv.inputs = {**sv.inputs, "relates_to": relates}
        return sv

    # Milestone, Goal, Project: tổng hợp (AG, VG); Goal theo GA1/GA2
    if not ch:
        return SV(UNKNOWN, INSUFFICIENT, NO_EVIDENCE, "AG4(empty)", inputs={"children": []})
    p, pr = agg_progress([done[c]["OS"].progress for c in ch])
    v, vr, reason = agg_verification([done[c]["OS"] for c in ch])
    sv = SV(p, v, reason, f"{pr}+{vr}", inputs={"children": [list(c) for c in ch]})
    if t == "goal":
        if plan.goal_criteria(i):  # GA1: tiêu chí mục tiêu đã nằm trong tập con được tổng hợp
            sv.rule = "GA1+" + sv.rule
        elif sv.progress == COMPLETED:  # GA2: xong kế hoạch, chưa có thước đo mục tiêu
            sv.progress, sv.rule = IN_PROGRESS, "GA2+" + sv.rule
            if sv.verification == SUPPORTED:
                sv.verification, sv.reason = INSUFFICIENT, GOAL_NOT_ASSESSED
            sv.note = "Mọi Milestone đã hoàn thành theo bằng chứng; mức đạt mục tiêu cần GVHD đánh giá."
    return sv


def _basis_inputs(sup: list, ref: list) -> dict:
    return {
        "support_links": [i for k, i in sup if k == "link"],
        "refute_links": [i for k, i in ref if k == "link"],
        "support_verifications": [i for k, i in sup if k == "verification"],
        "refute_verifications": [i for k, i in ref if k == "verification"],
    }


def discrepancies(states: dict[Key, dict[str, SV]]) -> dict[tuple[Key, str], str]:
    out = {}
    for key, persp in states.items():
        for a, b in PAIRS:
            out[(key, f"{a}-{b}")] = compare(persp[a].progress, persp[b].progress)
    return out
