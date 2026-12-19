"""C2 – hợp nhất tên gọi giữa các nguồn (LLR-02.7; C5 dùng lại khi liên kết).

Một công việc có thể được gọi bằng mã (T3), bằng tên trong kế hoạch (“Huấn luyện mô hình cơ sở”), bằng cách viết
trong đề cương, hay bằng tên trong issue/biên bản họp (“script train baseline”). Bộ giải tên đưa các cách gọi đó
về cùng một đối tượng kế hoạch theo thứ tự tin cậy giảm dần:

  1. mã chính xác có trong kế hoạch                         -> via=code,    điểm 1.0
  2. bí danh đã xác nhận xuất hiện nguyên cụm trong văn bản -> via=alias,   điểm 0.9
  3. độ trùng nội dung với tên/mô tả/bí danh của đối tượng  -> via=overlap, điểm = độ trùng (tối đa 0.85, cần ≥ 0.34)

Kết quả có cờ `ambiguous` khi hai đối tượng khác nhau có điểm gần nhau; nơi gọi không tự liên kết khi mơ hồ.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import models as m
from ...core import find_codes, now, phrase_overlap, strip_accents

OBJ_TYPES = ("goal", "milestone", "task", "criterion")
ALIAS_SCORE = 0.9
OVERLAP_CAP = 0.85   # khớp nội dung không bao giờ vượt khớp mã hay bí danh nguyên cụm
MIN_OVERLAP = 0.34   # dưới ngưỡng này không coi là đã nhận ra đối tượng
AMBIGUITY_MARGIN = 0.1


def norm(text: str) -> str:
    t = strip_accents((text or "").lower())
    # dấu chấm và gạch chéo chỉ giữ khi nằm giữa từ (đường dẫn, số thập phân), không giữ ở cuối câu
    return " ".join(w for x in re.sub(r"[^\w/.]+", " ", t).split() if (w := x.strip("./")))


def plan_objects(db: Session, project_id: int) -> list[dict]:
    out = []
    for g in db.scalars(select(m.Goal).where(m.Goal.project_id == project_id)):
        out.append({"type": "goal", "id": g.id, "code": g.code, "text": g.description})
    for x in db.scalars(select(m.Milestone).where(m.Milestone.project_id == project_id)):
        out.append({"type": "milestone", "id": x.id, "code": x.code, "text": x.name})
    for t in db.scalars(select(m.Task).where(m.Task.project_id == project_id)):
        out.append({"type": "task", "id": t.id, "code": t.code, "text": t.title, "context": t.description or ""})
    t_code = {o["id"]: o["code"] for o in out if o["type"] == "task"}
    for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id)):
        out.append({"type": "criterion", "id": c.id, "code": c.code, "text": c.description, "parent": t_code.get(c.task_id)})
    return out


def aliases(db: Session, project_id: int, status: str | None = "CONFIRMED") -> list[m.EntityAlias]:
    q = select(m.EntityAlias).where(m.EntityAlias.project_id == project_id)
    if status:
        q = q.where(m.EntityAlias.status == status)
    return list(db.scalars(q.order_by(m.EntityAlias.object_type, m.EntityAlias.object_id, m.EntityAlias.id)))


def add_alias(db: Session, project_id: int, obj: tuple[str, int], alias: str, *, source: str, method: str = "RULE",
              status: str = "CONFIRMED", user_id: int | None = None, note: str | None = None) -> m.EntityAlias | None:
    """Thêm bí danh (bỏ qua nếu trùng). Bí danh đã bị bác bỏ không tự quay lại."""
    a_norm = norm(alias)
    if len(a_norm.split()) < 2 and not find_codes(alias):
        return None  # một từ đơn quá dễ trùng nhầm
    cur = db.scalar(select(m.EntityAlias).where(m.EntityAlias.project_id == project_id, m.EntityAlias.object_type == obj[0],
                                                m.EntityAlias.object_id == obj[1], m.EntityAlias.alias_norm == a_norm))
    if cur:
        if cur.status == "PROPOSED" and status == "CONFIRMED":
            cur.status, cur.reviewed_by = "CONFIRMED", user_id
        return cur
    al = m.EntityAlias(project_id=project_id, object_type=obj[0], object_id=obj[1], alias=alias.strip()[:500],
                       alias_norm=a_norm, source=source, method=method, status=status, created_at=now(),
                       created_by=user_id, note=note)
    db.add(al)
    db.flush()
    return al


def sync_plan_aliases(db: Session, project_id: int) -> int:
    """Tên trong kế hoạch là bí danh hiển nhiên; đồng bộ lại sau mỗi lần lưu kế hoạch."""
    objs = plan_objects(db, project_id)
    keep = set()
    n = 0
    for o in objs:
        al = add_alias(db, project_id, (o["type"], o["id"]), o["text"], source="plan")
        if al is not None:
            keep.add(al.id)
            n += 1
    for al in db.scalars(select(m.EntityAlias).where(m.EntityAlias.project_id == project_id, m.EntityAlias.source == "plan")):
        if al.id not in keep:
            db.delete(al)  # tên cũ của đối tượng đã đổi tên: bí danh sinh tự động, không phải dữ liệu người dùng
    return n


def resolve_mention(db: Session, project_id: int, text: str, types: tuple[str, ...] = OBJ_TYPES,
                    extra_aliases: dict[str, list[str]] | None = None, objects: list[dict] | None = None,
                    alias_rows: list[m.EntityAlias] | None = None) -> dict:
    """-> {"best": {type,id,code,score,via,matched} | None, "candidates": [...], "ambiguous": bool}"""
    objs = [o for o in (objects if objects is not None else plan_objects(db, project_id)) if o["type"] in types]
    by_code = {o["code"]: o for o in objs}
    by_key = {(o["type"], o["id"]): o for o in objs}
    t_norm = f" {norm(text)} "
    scores: dict[tuple, dict] = {}

    def offer(o: dict, score: float, via: str, matched: str) -> None:
        k = (o["type"], o["id"])
        if k not in scores or score > scores[k]["score"]:
            scores[k] = {"type": o["type"], "id": o["id"], "code": o["code"], "score": round(score, 3), "via": via, "matched": matched}

    for c in find_codes(text):
        if c in by_code:
            offer(by_code[c], 1.0, "code", c)

    al_list = [(a.object_type, a.object_id, a.alias, norm(a.alias))
               for a in (alias_rows if alias_rows is not None else aliases(db, project_id))]
    for code, names in (extra_aliases or {}).items():
        if code in by_code:
            o = by_code[code]
            al_list += [(o["type"], o["id"], n, norm(n)) for n in names]
    texts: dict[tuple, list[str]] = {}
    named: list[tuple[str, dict, str]] = []
    for ot, oid, alias, a_norm in al_list:
        o = by_key.get((ot, oid))
        if not o:
            continue
        texts.setdefault((ot, oid), []).append(alias)
        if a_norm and f" {a_norm} " in t_norm:
            named.append((a_norm, o, alias))
    # tên dài trước: tên ngắn nằm trong tên dài đã nhận ra thì không tính là được nhắc tới
    left = t_norm
    for a_norm in sorted({a for a, *_ in named}, key=lambda a: (-len(a), a)):
        if f" {a_norm} " in left:
            for a, o, alias in named:
                if a == a_norm:
                    offer(o, ALIAS_SCORE, "alias", alias)
            left = left.replace(f" {a_norm} ", " | ")

    for o in objs:
        cands = [o["text"]] + texts.get((o["type"], o["id"]), [])
        best = max((phrase_overlap(text, c), c) for c in cands)
        if o.get("context"):
            best = max(best, (0.8 * phrase_overlap(text, o["context"]), o["context"]))
        if best[0] > 0:
            offer(o, min(best[0], OVERLAP_CAP), "overlap", best[1])

    ranked = sorted(scores.values(), key=lambda s: (-s["score"], s["type"] != "task", s["code"]))
    best = ranked[0] if ranked and (ranked[0]["via"] != "overlap" or ranked[0]["score"] >= MIN_OVERLAP) else None
    ambiguous = bool(best and len(ranked) > 1 and best["via"] == "overlap"
                     and ranked[1]["score"] >= best["score"] - AMBIGUITY_MARGIN
                     and not _related(ranked[0], ranked[1], by_code))
    if best and best["via"] == "alias":  # cùng một cách gọi chỉ hai đối tượng khác nhau
        ambiguous = any(r["via"] == "alias" and norm(r["matched"]) == norm(best["matched"]) and not _related(best, r, by_code) for r in ranked[1:])
    return {"best": best, "candidates": ranked[:5], "ambiguous": ambiguous}


def _related(a: dict, b: dict, by_code: dict) -> bool:
    """Tiêu chí và công việc chứa nó không coi là mơ hồ với nhau (cùng chỉ một phần việc)."""
    pa, pb = by_code.get(a["code"], {}).get("parent"), by_code.get(b["code"], {}).get("parent")
    return pa == b["code"] or pb == a["code"]
