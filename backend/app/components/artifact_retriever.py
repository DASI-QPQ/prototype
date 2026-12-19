"""C4 – Artifact Retriever (cơ chế truy xuất, D4 §3.3).

Lọc phạm vi theo đề tài và thời điểm -> ba kênh song song (từ khóa, mô tả, đồ thị) -> hợp nhất RRF -> định vị bằng
chứng trong nội dung GỐC -> gói ứng viên cho C5.
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import now, tokenize
from ..llm.embed import embed, model_name
from .artifact_indexer import INDEX_VERSION
from .locate import locate_best
from .provenance import Run


def scope_versions(db: Session, project_id: int, t: datetime) -> list[m.ArtifactVersion]:
    """Phạm vi truy xuất: phiên bản mới nhất (tại t) của từng Artifact của đề tài (P8)."""
    rows = db.scalars(select(m.ArtifactVersion).where(m.ArtifactVersion.project_id == project_id,
                                                      m.ArtifactVersion.occurred_at <= t)
                      .order_by(m.ArtifactVersion.artifact_id, m.ArtifactVersion.occurred_at, m.ArtifactVersion.id))
    latest: dict[int, m.ArtifactVersion] = {}
    for v in rows:
        latest[v.artifact_id] = v
    return [v for v in latest.values() if not v.deleted]


def _bm25(query: list[str], docs: dict[int, m.ArtifactIndex], k1=1.5, b=0.75) -> list[int]:
    if not docs or not query:
        return []
    N = len(docs)
    avgdl = sum(d.length for d in docs.values()) / N or 1
    df = Counter()
    for d in docs.values():
        for term in set(d.terms):
            df[term] += 1
    scores = {}
    for vid, d in docs.items():
        s = 0.0
        for q in set(query):
            f = d.terms.get(q, 0)
            if not f:
                continue
            idf = math.log(1 + (N - df[q] + 0.5) / (df[q] + 0.5))
            s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * d.length / avgdl))
        if s > 0:
            scores[vid] = s
    return sorted(scores, key=scores.get, reverse=True)


def _graph(db: Session, project_id: int, task_id: int | None, versions: dict[int, m.ArtifactVersion]) -> list[int]:
    if not task_id:
        return []
    by_art = {v.artifact_id: vid for vid, v in versions.items()}
    ranked: list[int] = []
    # Artifact đã có relates_to (CONFIRMED) tới Task, và các tệp cùng commit với chúng
    q = (select(m.Evidence.artifact_id, m.Evidence.artifact_version).join(m.TraceLink, m.TraceLink.source_id == m.Evidence.id)
         .where(m.TraceLink.project_id == project_id, m.TraceLink.source_type == "evidence",
                m.TraceLink.target_type == "task", m.TraceLink.target_id == task_id,
                m.TraceLink.status == "CONFIRMED", m.TraceLink.closed_at.is_(None)))
    commits = set()
    for aid, ver in db.execute(q):
        if aid in by_art and by_art[aid] not in ranked:
            ranked.append(by_art[aid])
        commits.add(ver)
    for vid, v in versions.items():
        if v.meta.get("commit") in commits and vid not in ranked:
            ranked.append(vid)
    task = db.get(m.Task, task_id)
    if task and task.assignee_id:
        for vid, v in versions.items():
            if v.author_user_id == task.assignee_id and vid not in ranked:
                ranked.append(vid)
    return ranked


def retrieve(db: Session, project_id: int, target: dict, t: datetime | None = None, top_k: int | None = None,
             exclude_types: tuple[str, ...] = ()) -> dict:
    """target = {type, id, text, context, task_id}. -> gói bằng chứng ứng viên (D4 Bảng 3.6)."""
    t = t or now()
    top_k = top_k or settings.retrieval_top_k
    run = Run(db, project_id, "C4", "retrieve", plan=f"{INDEX_VERSION}/rrf-k{settings.rrf_k}",
              attrs={"target": f"{target['type']}:{target['id']}"})
    versions = {v.id: v for v in scope_versions(db, project_id, t)}
    arts = {a.id: a for a in db.scalars(select(m.Artifact).where(m.Artifact.project_id == project_id))}
    versions = {vid: v for vid, v in versions.items() if arts[v.artifact_id].type not in exclude_types}
    idx = {i.artifact_version_id: i for i in db.scalars(select(m.ArtifactIndex)
                                                       .where(m.ArtifactIndex.artifact_version_id.in_(list(versions) or [0])))}
    query = f"{target['text']} {target.get('context', '')}"
    qtok = tokenize(query)
    ch_kw = _bm25(qtok, idx)[:20]
    ch_desc: list[int] = []
    if idx:
        qv = embed(query)
        ch_desc = list(db.scalars(select(m.ArtifactIndex.artifact_version_id)
                                  .where(m.ArtifactIndex.artifact_version_id.in_(list(idx)),
                                         m.ArtifactIndex.embedding_model == model_name())
                                  .order_by(m.ArtifactIndex.embedding.cosine_distance(qv)).limit(20)))
    ch_graph = _graph(db, project_id, target.get("task_id"), versions)[:20]
    channels = {"keyword": ch_kw, "description": ch_desc, "graph": ch_graph}
    fused: dict[int, float] = {}
    found_by: dict[int, list[str]] = {}
    for name, lst in channels.items():
        for rank, vid in enumerate(lst, 1):
            fused[vid] = fused.get(vid, 0) + 1.0 / (settings.rrf_k + rank)
            found_by.setdefault(vid, []).append(name)
    # chỉ giữ ứng viên có ít nhất tín hiệu từ khóa hoặc đồ thị (kênh mô tả luôn trả về đủ 20)
    ranked = [vid for vid in sorted(fused, key=fused.get, reverse=True)
              if set(found_by[vid]) & {"keyword", "graph"}][:top_k]
    cands = []
    for r, vid in enumerate(ranked, 1):
        v = versions[vid]
        a = arts[v.artifact_id]
        loc = locate_best(a.type, a.group, v.meta.get("path", a.title), v.version, v.content, query, v.meta)
        cands.append({"artifact_id": a.id, "artifact_type": a.type, "title": a.title, "uri": a.uri,
                      "version_id": v.id, "version": v.version, "rank": r, "score": round(fused[vid], 5),
                      "channels": found_by[vid], **loc})
        run.used("artifact_version", vid)
    run.finish(None, candidates=len(cands))
    return {
        "target": {k: target.get(k) for k in ("type", "id", "text")},
        "candidates": cands,
        "scope": {"artifacts_in_scope": len(versions), "until": t.isoformat(),
                  "sources": sorted({a.source for a in arts.values()})},
        "provenance": {"activity_id": run.id, "index_version": INDEX_VERSION, "rrf_k": settings.rrf_k},
    }
