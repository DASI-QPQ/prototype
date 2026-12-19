"""C3 – Artifact Indexer (cơ chế truy xuất, D4 §3.3).

Lập ba biểu diễn cho mỗi phiên bản Artifact: từ khóa (BM25), mô tả do LLM sinh (embedding, pgvector), đồ thị (quan hệ
cấu trúc, Trace Link đã xác nhận, quan hệ PROV). Mô tả do LLM sinh chỉ dùng để tìm, không dùng làm bằng chứng (P1). LLM
lỗi thì mô tả để trống; kênh từ khóa và đồ thị vẫn dùng được.
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy.orm import Session

from .. import models as m
from ..core import now, tokenize
from ..llm.base import PROMPT_VERSIONS, LLMError, get_llm
from ..llm.embed import embed, model_name
from .provenance import Run

INDEX_VERSION = "idx-v1"


def index_versions(db: Session, project_id: int, versions: list[m.ArtifactVersion]) -> int:
    if not versions:
        return 0
    llm = get_llm()
    run = Run(db, project_id, "C3", "index", plan=f"{INDEX_VERSION}/{PROMPT_VERSIONS['describe']}",
              attrs={"llm": llm.name})
    n = failed = 0
    down = False  # dịch vụ LLM lỗi: các phiên bản còn lại để trống mô tả, không chờ từng lời gọi
    for v in versions:
        if v.deleted or db.get(m.ArtifactIndex, v.id):
            continue
        art = db.get(m.Artifact, v.artifact_id)
        text = f"{art.title}\n{v.meta.get('message', '')}\n{v.content}"
        terms = Counter(tokenize(text))
        desc = ""
        if not down:
            try:
                desc = llm.describe_artifact(art.type, art.title, v.content, v.meta)
            except LLMError as e:
                down = e.unavailable
        failed += not desc
        db.add(m.ArtifactIndex(artifact_version_id=v.id, project_id=project_id, artifact_id=art.id, terms=dict(terms),
                               length=sum(terms.values()), description=desc, embedding=embed(desc + "\n" + art.title),
                               embedding_model=model_name(), indexed_at=now()))
        run.used("artifact_version", v.id)
        n += 1
    run.finish(None, indexed=n, **({"llm_failed": failed} if failed else {}))
    return n
