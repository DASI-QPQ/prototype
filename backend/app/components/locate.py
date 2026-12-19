"""Định vị bằng chứng trong nội dung gốc (D3 §3.3–3.4: granularity + locator theo nhóm Artifact)."""
from __future__ import annotations

import csv
import io
import json
import re

from ..core import sha256, strip_accents, tokenize

CODE_EXT = (".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rb", ".c", ".cpp", ".cs", ".kt", ".php", ".rs")


def infer_type(path: str) -> tuple[str, str]:
    """Suy loại Artifact (D3 Bảng 3.3) từ đường dẫn tệp. -> (type, group)"""
    p = path.lower()
    if p.endswith(CODE_EXT):
        return "source_file", "code"
    if p.endswith(".ipynb"):
        return "notebook", "data"
    if p.endswith((".csv", ".tsv", ".parquet", ".jsonl")) or (p.endswith(".json") and "data" in p):
        if p.startswith(("results/", "result/", "outputs/")) or "metric" in p or "result" in p:
            return "result_table", "data"
        return "dataset", "data"
    if p.endswith(".log") or p.startswith(("experiments/", "logs/")):
        return "experiment_log", "data"
    if p.endswith((".pptx", ".key")):
        return "slide", "presentation"
    if p.endswith((".mp4", ".webm")):
        return "demo_video", "presentation"
    if "minutes" in p or "bien_ban" in p or "meeting" in p:
        return "meeting_minutes", "communication"
    return "document", "document"


GROUP_OF = {
    "repository": "code", "commit": "code", "pull_request": "code", "source_file": "code", "test_run": "code",
    "document": "document", "dataset": "data", "notebook": "data", "experiment_log": "data", "result_table": "data",
    "issue": "work", "board_card": "work", "meeting_minutes": "communication", "review_comment": "communication",
    "slide": "presentation", "demo_video": "presentation", "proposal": "plan",
}


# ------------------------------------------------------------------ mã nguồn
def code_symbols(content: str) -> list[dict]:
    lines = content.splitlines()
    out = []
    for i, ln in enumerate(lines):
        m = re.match(r"^(\s*)(?:async\s+)?(def|class|function)\s+(\w+)", ln)
        if not m:
            continue
        indent = len(m.group(1))
        end = i
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if s.strip() and (len(s) - len(s.lstrip())) <= indent and not s.lstrip().startswith((")", "]", "}")):
                break
            end = j
        while end > i and not lines[end].strip():
            end -= 1
        out.append({"symbol": m.group(3), "kind": m.group(2), "line_start": i + 1, "line_end": end + 1,
                    "text": "\n".join(lines[i:end + 1])})
    return out


# ------------------------------------------------------------------ tài liệu
def doc_paragraphs(content: str) -> list[dict]:
    out, section, pos, idx = [], "", 0, 0
    for block in re.split(r"(\n\s*\n)", content):
        start = pos
        pos += len(block)
        text = block.strip()
        if not text:
            continue
        h = re.match(r"^#+\s*(.+)$", text.splitlines()[0])
        if h:
            section = h.group(1).strip()
            rest = "\n".join(text.splitlines()[1:]).strip()
            if not rest:
                continue
            text = rest
        idx += 1
        out.append({"section": section, "paragraph": idx, "char_start": start, "char_end": pos, "text": text})
    return out


# ------------------------------------------------------------------ bảng dữ liệu
def table_info(content: str) -> dict:
    rows = list(csv.reader(io.StringIO(content)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return {"header": [], "rows": 0}
    return {"header": rows[0], "rows": len(rows) - 1, "data": rows[1:]}


def _score(query_toks: set[str], text: str) -> float:
    t = set(tokenize(text))
    return len(query_toks & t) / (len(query_toks) or 1)


def locate_best(artifact_type: str, group: str, path: str, version: str, content: str, query: str,
                meta: dict | None = None) -> dict:
    """Trả Evidence ứng viên ở cấp mịn nhất đủ để kiểm chứng (nguyên tắc D3 §3.3)."""
    q = set(tokenize(query))
    meta = meta or {}
    if artifact_type == "commit":
        return _ev(content[:1500], "commit", {"commit": version, "message": meta.get("message", "")})
    if artifact_type == "test_run":
        return _ev(content[:3000], "test_run", {"run_id": version, "commit": meta.get("commit")})
    if group == "code" and content:
        syms = code_symbols(content)
        if syms:
            best = max(syms, key=lambda s: _score(q, s["symbol"] + " " + s["text"]))
            if _score(q, best["symbol"] + " " + best["text"]) > 0:
                return _ev(best["text"], "function",
                           {"path": path, "symbol": best["symbol"], "line_start": best["line_start"],
                            "line_end": best["line_end"]})
        lines = content.splitlines()
        return _ev("\n".join(lines[:60]), "file", {"path": path, "line_start": 1, "line_end": min(60, len(lines))})
    if group == "data" and artifact_type in ("dataset", "result_table") and content:
        info = table_info(content)
        lines = content.splitlines()
        excerpt = "\n".join(lines[:25]) + (f"\n… ({info['rows']} dòng dữ liệu)" if len(lines) > 25 else "")
        return _ev(excerpt, "table", {"path": path, "rows": info["rows"], "header": info["header"]})
    paras = doc_paragraphs(content or "")
    if paras:
        best = max(paras, key=lambda p: _score(q, p["section"] + " " + p["text"]))
        return _ev(best["text"], "paragraph", {"path": path, "section": best["section"],
                                               "paragraph": best["paragraph"], "char_start": best["char_start"],
                                               "char_end": best["char_end"]})
    return _ev((content or "")[:2000], "document", {"path": path})


def _ev(excerpt: str, granularity: str, locator: dict) -> dict:
    return {"excerpt": excerpt, "granularity": granularity, "locator": locator, "content_hash": sha256(excerpt)}


def relocate(locator: dict, granularity: str, content: str) -> str | None:
    """Lấy lại nội dung tại cùng bộ định vị ở phiên bản mới (U6). None nếu không còn."""
    if granularity == "function":
        for s in code_symbols(content):
            if s["symbol"] == locator.get("symbol"):
                return s["text"]
        return None
    if granularity == "paragraph":
        for p in doc_paragraphs(content):
            if p["section"] == locator.get("section") and p["paragraph"] == locator.get("paragraph"):
                return p["text"]
        return None
    if granularity == "table":
        lines = content.splitlines()
        info = table_info(content)
        return "\n".join(lines[:25]) + (f"\n… ({info['rows']} dòng dữ liệu)" if len(lines) > 25 else "")
    if granularity == "file":
        lines = content.splitlines()
        return "\n".join(lines[:60])
    if granularity == "document":
        return content[:2000]
    return None


def parse_test_run(content: str) -> dict:
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return {}


def metric_value(content: str, metric: str) -> float | None:
    """Giá trị chỉ số ghi trong sản phẩm, cho phép kiểm `metric_threshold`: cột của bảng CSV hoặc dạng 'accuracy: 0.72'."""
    def num(s: str) -> float | None:
        try:
            return float(s.replace(",", "."))
        except ValueError:
            return None

    t = strip_accents((content or "").lower())
    lines = [ln for ln in t.splitlines() if ln.strip()]
    if lines and "," in lines[0] and metric in lines[0]:
        header = [h.strip() for h in lines[0].split(",")]
        if metric in header:
            idx = header.index(metric)
            for ln in reversed(lines[1:]):
                cells = [c.strip() for c in ln.split(",")]
                if idx < len(cells) and (v := num(cells[idx])) is not None:
                    return v
    mt = re.search(rf"{metric}[^\d\n]{{0,25}}([\d]+(?:[.,]\d+)?)", t)
    return num(mt.group(1)) if mt else None
