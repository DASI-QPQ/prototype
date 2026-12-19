"""C1 – Artifact Collector.

Đưa dữ liệu từ mọi nguồn về bản ghi chuẩn hóa Artifact + phiên bản (tài liệu thu thập, Bảng 3.1),
định danh phiên bản theo nguồn (Bảng 3.2), không tạo bản ghi trùng (§3.4, §5.2), ánh xạ tác giả về
User (§3.3), lưu nội dung từng phiên bản và ghi nguồn gốc theo PROV (Git2PROV).
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import now, sha256
from .locate import GROUP_OF, infer_type
from .provenance import Run, agent_for_user, emit, relate


def _map_author(db: Session, project_id: int, login: str | None, email: str | None = None) -> int | None:
    if not login and not email:
        return None
    q = (select(m.User).join(m.ProjectMember, m.ProjectMember.user_id == m.User.id)
         .where(m.ProjectMember.project_id == project_id))
    for u in db.scalars(q):
        if (login and u.github_login and u.github_login.lower() == login.lower()) or (email and u.email == email):
            return u.id
    return None


def ingest_version(db: Session, run: Run, project_id: int, *, source: str, uri: str, type_: str, title: str,
                   content: str, version: str | None, occurred_at: datetime, author_login: str | None = None,
                   author_user_id: int | None = None, meta: dict | None = None, deleted: bool = False,
                   generated_by: tuple[str, int] | None = None) -> m.ArtifactVersion | None:
    """Ghi một phiên bản Artifact. Trả None nếu phiên bản đã có (thu lại cùng khóa không tạo bản ghi mới)."""
    group = GROUP_OF.get(type_, "document")
    art = db.scalar(select(m.Artifact).where(m.Artifact.project_id == project_id, m.Artifact.source == source,
                                             m.Artifact.uri == uri))
    if not art:
        art = m.Artifact(project_id=project_id, type=type_, group=group, source=source, uri=uri, title=title,
                         created_at=occurred_at)
        db.add(art)
        db.flush()
        relate(db, project_id, "wasGeneratedBy", "artifact", art.id, "activity", run.id)
    chash = sha256(content)
    version = version or chash[:12]
    if db.scalar(select(m.ArtifactVersion.id).where(m.ArtifactVersion.artifact_id == art.id,
                                                    m.ArtifactVersion.version == version)):
        return None
    prev = db.scalar(select(m.ArtifactVersion).where(m.ArtifactVersion.artifact_id == art.id)
                     .order_by(m.ArtifactVersion.occurred_at.desc(), m.ArtifactVersion.id.desc()).limit(1))
    if prev and prev.content_hash == chash and not deleted and source in ("gdrive", "upload"):
        return None  # nội dung trùng phiên bản đã lưu -> không tạo phiên bản mới (§4.3)
    uid = author_user_id or _map_author(db, project_id, author_login, (meta or {}).get("author_email"))
    av = m.ArtifactVersion(artifact_id=art.id, project_id=project_id, version=version, content_hash=chash,
                           content=content or "", deleted=deleted, author_login=author_login, author_user_id=uid,
                           occurred_at=occurred_at, recorded_at=now(), prev_version_id=prev.id if prev else None,
                           meta={**(meta or {}), "author_unmapped": uid is None and bool(author_login)})
    db.add(av)
    db.flush()
    # PROV: phiên bản là dạng cụ thể của Artifact; bản sửa của phiên bản trước; được quy cho tác giả
    relate(db, project_id, "specializationOf", "artifact_version", av.id, "artifact", art.id)
    if prev:
        relate(db, project_id, "wasRevisionOf", "artifact_version", av.id, "artifact_version", prev.id)
    if uid:
        relate(db, project_id, "wasAttributedTo", "artifact_version", av.id, "agent", agent_for_user(db, uid).id)
    if generated_by:  # tệp tại commit được tạo bởi commit (Activity theo Git2PROV)
        relate(db, project_id, "wasGeneratedBy", "artifact_version", av.id, *generated_by)
    run.generated("artifact_version", av.id)
    emit(db, project_id, "ArtifactVersionCollected",
         {"artifact_id": art.id, "version_id": av.id, "version": version, "uri": uri, "type": type_},
         occurred_at=occurred_at, activity_id=run.id)
    return av


def ingest_commit(db: Session, run: Run, project_id: int, source: str, repo: str, commit: dict) -> list[m.ArtifactVersion]:
    """commit = {sha, message, branch?, author, author_email?, date, files: {path: content|None}}"""
    sha = commit["sha"]
    when = commit["date"] if isinstance(commit["date"], datetime) else datetime.fromisoformat(commit["date"])
    files = commit.get("files", {})
    summary = f"commit {sha}\nbranch: {commit.get('branch', 'main')}\nauthor: {commit.get('author')}\n\n" \
              f"{commit['message']}\n\nfiles:\n" + "\n".join(f"  {p}{' (deleted)' if c is None else ''}" for p, c in files.items())
    out = []
    cv = ingest_version(db, run, project_id, source=source, uri=f"{repo}@{sha}", type_="commit",
                        title=commit["message"].splitlines()[0][:200], content=summary, version=sha, occurred_at=when,
                        author_login=commit.get("author"),
                        meta={"message": commit["message"], "branch": commit.get("branch", "main"),
                              "files": list(files), "author_email": commit.get("author_email"), "repo": repo})
    if cv:
        out.append(cv)
    for path, content in files.items():
        t, _ = infer_type(path)
        v = ingest_version(db, run, project_id, source=source, uri=f"{repo}:{path}", type_=t, title=path,
                           content=content or "", version=sha, occurred_at=when, author_login=commit.get("author"),
                           meta={"path": path, "commit": sha, "message": commit["message"],
                                 "branch": commit.get("branch", "main"), "repo": repo},
                           deleted=content is None, generated_by=("artifact_version", cv.id) if cv else None)
        if v:
            out.append(v)
    return out


def ingest_test_run(db: Session, run: Run, project_id: int, source: str, repo: str, tr: dict) -> list[m.ArtifactVersion]:
    """tr = {run_id, commit, date, workflow, conclusion, tests: [{test, outcome, message?}]}"""
    when = tr["date"] if isinstance(tr["date"], datetime) else datetime.fromisoformat(tr["date"])
    content = json.dumps({k: v for k, v in tr.items() if k != "date"}, ensure_ascii=False, indent=1)
    v = ingest_version(db, run, project_id, source=source, uri=f"{repo}/runs/{tr['run_id']}", type_="test_run",
                       title=f"{tr.get('workflow', 'tests')} #{tr['run_id']} – {tr.get('conclusion')}",
                       content=content, version=str(tr["run_id"]), occurred_at=when,
                       meta={"commit": tr.get("commit"), "conclusion": tr.get("conclusion"), "repo": repo})
    return [v] if v else []


def ingest_issue(db: Session, run: Run, project_id: int, source: str, repo: str, issue: dict) -> list[m.ArtifactVersion]:
    when = issue["updated_at"] if isinstance(issue["updated_at"], datetime) else datetime.fromisoformat(issue["updated_at"])
    content = f"#{issue['number']} {issue['title']}\nstate: {issue.get('state')}\n\n{issue.get('body') or ''}"
    v = ingest_version(db, run, project_id, source=source, uri=f"{repo}/issues/{issue['number']}", type_="issue",
                       title=f"#{issue['number']} {issue['title']}", content=content, version=when.isoformat(),
                       occurred_at=when, author_login=issue.get("author"),
                       meta={"message": issue["title"], "state": issue.get("state"), "repo": repo})
    return [v] if v else []


def upload_uri(role: str, title: str) -> str:
    """Tệp SV nộp là Artifact riêng dù trùng tên với tệp của GVHD: nếu chung, bản SV nộp đè sẽ thành phiên bản mới và
    làm liên kết GVHD đã xác nhận bị đánh dấu cần kiểm tra lại, tức mất hiệu lực."""
    return f"upload:sv:{title}" if role == "supervisee" else f"upload:{title}"


def ingest_upload(db: Session, run: Run, project_id: int, *, user_id: int, role: str, title: str, type_: str, content: str,
                  occurred_at: datetime, uri: str | None = None, source: str = "upload") -> m.ArtifactVersion | None:
    """Nhập trực tiếp (§4.4): phiên bản = mã băm tệp; tác giả = người đăng nhập; nguồn gốc yếu hơn.
    role là vai trò người nộp lúc nộp, lưu lại để phép kiểm tự động không đổi kết quả khi thành viên đổi."""
    return ingest_version(db, run, project_id, source=source, uri=uri or upload_uri(role, title), type_=type_, title=title,
                          content=content, version=None, occurred_at=occurred_at, author_user_id=user_id,
                          meta={"path": title, "weak_provenance": source == "upload", "uploader_role": role,
                                "note": "Chỉ biết người nộp và thời điểm nộp; không biết tệp được tạo thế nào."})
