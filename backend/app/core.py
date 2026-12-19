"""Tiện ích dùng chung: đồng hồ (cho phép mô phỏng thời gian khi phát lại kịch bản), băm, tách từ."""
import contextvars
import hashlib
import re
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

_sim_now: contextvars.ContextVar[datetime | None] = contextvars.ContextVar("sim_now", default=None)

LOCAL_TZ = timezone(timedelta(hours=7))  # giờ Việt Nam, cho mọi mốc thời gian viết thành chữ


def now() -> datetime:
    v = _sim_now.get()
    return v if v is not None else datetime.now(timezone.utc)


@contextmanager
def simulated_time(t: datetime):
    token = _sim_now.set(t)
    try:
        yield
    finally:
        _sim_now.reset(token)


def is_simulated() -> bool:
    """Đang phát lại kịch bản hoặc tình huống mẫu (đồng hồ mô phỏng)."""
    return _sim_now.get() is not None


def set_sim_time(t: datetime | None):
    _sim_now.set(t)


def sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def strip_accents(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


_WORD = re.compile(r"[\w]+", re.UNICODE)
_STOP = {
    # tiếng Việt (đã bỏ dấu) + tiếng Anh — danh sách ngắn
    "va", "cua", "cho", "cac", "nhung", "mot", "duoc", "trong", "voi", "la", "da", "dang", "co", "khong",
    "the", "and", "of", "to", "a", "in", "for", "is", "on", "with", "by", "be", "this", "that", "it",
    "tu", "den", "nay", "do", "khi", "de", "ve", "theo", "tren", "duoi", "hon", "cung", "nhu",
}


def tokenize(text: str) -> list[str]:
    """Tách từ: chữ thường, bỏ dấu, tách snake_case/camelCase, giữ cả định danh gốc."""
    out: list[str] = []
    for raw in _WORD.findall(text or ""):
        parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw).split("_")
        base = strip_accents(raw.lower())
        if len(base) > 1 and base not in _STOP:
            out.append(base)
        if len(parts) > 1:
            for p in parts:
                p = strip_accents(p.lower())
                if len(p) > 1 and p not in _STOP:
                    out.append(p)
    return out


TASK_CODE_RE = re.compile(r"(?<![A-Za-z0-9])(T\d+|AC\d+|M\d+|G\d+)(?![A-Za-z0-9])")


def find_codes(text: str) -> list[str]:
    return list(dict.fromkeys(TASK_CODE_RE.findall(text or "")))


def confidence_level(c: float) -> str:
    """Thang {Cao, Trung bình, Thấp} theo LLR-04.7 / NFR-03.2."""
    if c >= 0.75:
        return "HIGH"
    if c >= 0.5:
        return "MEDIUM"
    return "LOW"


def iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


# ------------------------------------------------------------------ độ trùng giữa hai cụm từ tiếng Việt
_PHRASE_STOP = {"va", "cua", "cho", "cac", "nhung", "mot", "duoc", "trong", "voi", "tren", "theo", "la", "co", "de", "tu"}


def _syllables(s: str) -> list[str]:
    return [w for w in re.findall(r"\w+", (s or "").lower()) if len(w) > 1]


def phrase_overlap(a: str, b: str) -> float:
    """Giữ dấu khi so khớp: bỏ dấu làm “dữ” trùng “đủ”, “bản” trùng “bán”. Tiếng Việt ghép từ bằng âm tiết: “dữ liệu”
    và “tài liệu” chung một âm tiết nhưng khác nghĩa, nên cặp âm tiết liền nhau được tính nặng hơn âm tiết đơn."""
    sa, sb = _syllables(a), _syllables(b)
    ta, tb = ({w for w in x if strip_accents(w) not in _PHRASE_STOP} for x in (sa, sb))
    uni = len(ta & tb) / max(1, min(len(ta), len(tb)))
    ba, bb = ({f"{p} {q}" for p, q in zip(x, x[1:])} for x in (sa, sb))
    bi = len(ba & bb) / max(1, min(len(ba), len(bb))) if ba and bb else 0.0
    return 0.7 * bi + 0.3 * uni
