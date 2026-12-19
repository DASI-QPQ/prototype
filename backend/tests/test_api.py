"""Kiểm thử tích hợp các luồng đọc/ghi qua REST API trên kịch bản mẫu đã phát lại.

Thứ tự trong tệp có ý nghĩa: kiểm thử đánh giá chạy trước (dữ liệu chưa bị sửa), các kiểm thử
ghi chạy sau và chỉ khẳng định điều không phụ thuộc vào nhau.
"""
from conftest import GV, SV_A, SV_B, as_user

P = "/api/projects"


def test_evaluation_passes_on_fresh_replay(seeded):
    ev = seeded["evaluation"]
    failed = [f"{s['id']}:{c['id']}" for s in ev["sections"] for c in s["checks"] if not c["pass"]]
    assert ev["passed"] == ev["total"], failed


def _pid(seeded):
    return seeded["pid"]


def _row(client, pid, code):
    rows = client.get(f"{P}/{pid}/states").json()["rows"]
    return next(r for r in rows if r["code"] == code)


# ------------------------------------------------------------------ đọc
def test_read_endpoints_respond(client, seeded):
    pid = _pid(seeded)
    for path in [
        "/api/health", "/api/system", "/api/users", "/api/me", f"{P}", f"{P}/{pid}", f"{P}/{pid}/plan",
        f"{P}/{pid}/reports", f"{P}/{pid}/artifacts", f"{P}/{pid}/links", f"{P}/{pid}/verifications",
        f"{P}/{pid}/states", f"{P}/{pid}/timeline", f"{P}/{pid}/discrepancies", f"{P}/{pid}/snapshots",
        f"{P}/{pid}/signals", f"{P}/{pid}/decisions", "/api/risk-policies", f"{P}/{pid}/events", f"{P}/{pid}/prov",
    ]:
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code, r.text[:200])


def test_demo_has_four_accounts_on_one_project_owned_by_the_supervisor(client, seeded):
    users = client.get("/api/users").json()
    assert [(u["full_name"], u["role"]) for u in users] == [
        ("Nguyễn Văn An", "supervisor"), ("Bùi Nhật Quí", "supervisee"), ("Trần Kiến Quốc", "supervisee"),
        ("Nguyễn Tấn Phúc", "supervisee")]
    for u in users:  # mỗi người thấy đúng một đề tài, cùng chủ đề tài và đủ bốn thành viên
        (p,) = client.get(P, headers=as_user(u["id"])).json()
        assert p["owner"]["id"] == GV and [x["user"]["id"] for x in p["members"]] == [x["id"] for x in users]


def test_names_never_reach_the_llm(seeded):
    """Bản ghi là đúng những gì đã gửi và nhận: không có họ tên, email hay tài khoản của bốn người."""
    from app.llm.recordings import path_for
    from app.seed.scenario import ACCOUNTS

    text = path_for("deepseek-flash").read_text("utf-8")
    for a in ACCOUNTS.values():
        assert a["name"] not in text and a["email"] not in text


def test_three_perspectives_for_t3_show_reported_vs_observed_gap(client, seeded):
    t3 = _row(client, _pid(seeded), "T3")
    assert t3["RS"]["progress"] == "COMPLETED"
    assert t3["OS"]["progress"] == "IN_PROGRESS"
    assert t3["OS"]["verification"] == "REFUTED"


def test_finding_trace_reaches_artifact_version(client, seeded):
    pid = _pid(seeded)
    mr4 = next(f for f in client.get(f"{P}/{pid}/signals").json() if f["risk_flag"] == "MR4")
    g = client.get(f"/api/signals/{mr4['id']}/trace").json()
    types = {n["type"] for n in g["nodes"]}
    assert {"signal_record", "state", "verification_result", "artifact_version"} <= types


def test_finding_trace_walks_the_three_decision_components(client, seeded):
    """Phát hiện do C10 ghi, dựa trên C9, dựa trên C8; cả ba chạy thay mặt GVHD và đồ thị không bị cắt ở trần số nút."""
    pid = _pid(seeded)
    for f in client.get(f"{P}/{pid}/signals").json():
        g = client.get(f"/api/signals/{f['id']}/trace").json()
        out = {}
        for e in g["edges"]:
            out.setdefault((e["from"], e["relation"]), []).append(e["to"])
        node = {n["key"]: n for n in g["nodes"]}
        assert len(node) < 160, f["risk_flag"]
        run, chain = out[(f"signal_record:{f['id']}", "wasGeneratedBy")][0], []
        while run:
            chain.append((node[run]["code"].split("#")[0], node[run]["label"]))
            assert out[(run, "actedOnBehalfOf")], chain
            run = out.get((run, "wasInformedBy"), [None])[0]
        assert chain == [("C10", "generate_actions"), ("C9", "detect_risks"), ("C8", "analyze_states")]
        for key, n in node.items():
            if n["type"] == "discrepancy":
                assert node[out[(key, "wasGeneratedBy")][0]]["code"].startswith("C8#")


def test_state_as_known_at_a_past_time(client, seeded):
    pid = _pid(seeded)
    first = client.get(f"{P}/{pid}/snapshots").json()[0]
    past = client.get(f"{P}/{pid}/states", params={"at": first["taken_at"]}).json()
    now = client.get(f"{P}/{pid}/states").json()
    assert past["rows"] and past != now


def test_open_discrepancies_compare_the_current_states(seeded):
    """Mỗi cặp góc nhìn của mỗi đối tượng có đúng một sai lệch đang mở, so đúng hai State hiện hành."""
    from app import models as m
    from app.components.state_rules import PAIRS, compare
    from app.db import SessionLocal

    with SessionLocal() as db:
        st = {(s.object_type, s.object_id, s.perspective): s for s in
              db.query(m.State).filter_by(project_id=_pid(seeded), valid_to=None)}
        ds = db.query(m.Discrepancy).filter_by(project_id=_pid(seeded), valid_to=None).all()
        objects = {k[:2] for k in st}
        assert objects and len(ds) == len({(d.object_type, d.object_id, d.pair) for d in ds}) == len(objects) * len(PAIRS)
        for d in ds:
            a, b = (st[(d.object_type, d.object_id, p)] for p in d.pair.split("-"))
            assert (d.state_a_id, d.state_b_id) == (a.id, b.id), (d.object_type, d.object_id, d.pair)
            assert d.result == compare(a.progress, b.progress)
            assert d.valid_from == max(a.valid_from, b.valid_from)


def test_snapshot_discrepancies_belong_to_snapshot_states(seeded):
    """Ảnh chụp phải được tạo sau bước so sánh cặp, nếu không nó giữ sai lệch của các State đã đóng."""
    from app import models as m
    from app.db import SessionLocal

    with SessionLocal() as db:
        snaps = db.query(m.StateSnapshot).filter_by(project_id=_pid(seeded)).all()
        assert snaps
        for snap in snaps:
            states = set(snap.state_ids)
            assert len(snap.discrepancy_ids) == len(states), snap.trigger  # 3 góc nhìn, 3 cặp
            for i in snap.discrepancy_ids:
                d = db.get(m.Discrepancy, i)
                assert {d.state_a_id, d.state_b_id} <= states, (snap.trigger, snap.taken_at, d.pair)


def test_provenance_covers_every_component(seeded):
    """Kịch bản đi qua C1–C11, mỗi lần chạy có Activity; C12 là nơi ghi nên không có Activity riêng."""
    from app import models as m
    from app.db import SessionLocal

    with SessionLocal() as db:
        seen = {c for (c,) in db.query(m.ProvActivity.component).filter_by(project_id=_pid(seeded)).distinct()}
        assert seen == {f"C{i}" for i in range(1, 12)}
        assert db.query(m.Event).filter_by(project_id=_pid(seeded)).count() and db.query(m.ProvRelation).count()


# ------------------------------------------------------------------ báo cáo
def test_report_parse_and_submit_only_by_student(client, seeded):
    pid = _pid(seeded)
    text = "Đã hoàn thành giao diện demo T6."
    parsed = client.post(f"{P}/{pid}/reports/parse", json={"content": text}).json()["claims"]
    assert any(a.get("target_code") == "T6" for c in parsed for a in c["atomic"])

    denied = client.post(f"{P}/{pid}/reports", json={"period": "Kỳ 6", "content": text}, headers=as_user(GV))
    assert denied.status_code == 403

    # C3: báo cáo phải kèm bản tách nhận định đã được SV xem lại; thiếu thì từ chối thay vì tự tách và gắn ngay
    raw = client.post(f"{P}/{pid}/reports", json={"period": "Kỳ 6", "content": text}, headers=as_user(SV_A))
    assert raw.status_code == 422

    ok = client.post(f"{P}/{pid}/reports", json={"period": "Kỳ 6", "content": text, "claims": parsed},
                     headers=as_user(SV_A))
    assert ok.status_code == 200, ok.text
    assert _row(client, pid, "T6")["RS"]["progress"] == "COMPLETED"


# ------------------------------------------------------------------ liên kết
def test_link_confirm_then_reject(client, seeded):
    pid = _pid(seeded)
    proposed = client.get(f"{P}/{pid}/links", params={"status": "PROPOSED"}).json()
    lk = next(x for x in proposed if not x["needs_recheck"])
    r = client.post(f"/api/links/{lk['id']}/review", json={"action": "confirm"}, headers=as_user(GV))
    assert r.status_code == 200 and r.json()["link"]["status"] == "CONFIRMED"
    r = client.post(f"/api/links/{lk['id']}/review", json={"action": "reject", "note": "nhầm"}, headers=as_user(GV))
    assert r.status_code == 200 and r.json()["link"]["status"] == "REJECTED"
    st = r.json()["pipeline"]["state"]  # một liên kết đổi: chỉ tính lại phần bị ảnh hưởng
    assert st["mode"] == "incremental" and 0 < st["recomputed"] < 20
    bad = client.post(f"/api/links/{lk['id']}/review", json={"action": "approve"}, headers=as_user(GV))
    assert bad.status_code == 422


def test_recheck_link_can_be_reextracted(client, seeded):
    pid = _pid(seeded)
    stale = [x for x in client.get(f"{P}/{pid}/links").json() if x["needs_recheck"]]
    assert stale, "kịch bản phải có liên kết cần kiểm tra lại (experiment_report v2)"
    r = client.post(f"/api/links/{stale[0]['id']}/review", json={"action": "reextract"}, headers=as_user(GV))
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ nộp tài liệu
def test_upload_creates_manual_link_and_rejects_duplicate(client, seeded):
    pid = _pid(seeded)
    body = {"title": "bien_ban_hop_tuan_12.md", "content": "Nhóm demo giao diện T6, giảng viên góp ý bố cục.",
            "targets": [{"code": "T6", "link_type": "relates_to", "rationale": "biên bản họp"}]}
    r = client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(GV))
    assert r.status_code == 200, r.text
    links = client.get(f"{P}/{pid}/links").json()
    assert any(x["method"] == "MANUAL" and x["link_type"] == "relates_to" for x in links)
    again = client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(GV))
    assert again.status_code == 409


def test_upload_rejects_unknown_link_type(client, seeded):
    """Kiểu liên kết lạ bị từ chối trước khi lưu: nếu không, SV tạo được liên kết CONFIRMED không qua GVHD."""
    pid = _pid(seeded)

    def counts():
        return len(client.get(f"{P}/{pid}/artifacts").json()), len(client.get(f"{P}/{pid}/links").json())
    before = counts()
    for bad in ("abc", "", "reports_on"):  # reports_on có thật nhưng chỉ do báo cáo sinh ra
        body = {"title": "kieu_la.md", "content": f"Kiểu liên kết {bad}.",
                "targets": [{"code": "AC5", "link_type": "satisfies"}, {"code": "AC5", "link_type": bad}]}
        r = client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A))
        assert r.status_code == 422, (bad, r.text)
    assert counts() == before


def test_student_evidence_link_needs_lecturer_confirmation(client, seeded):
    """C1: SV không tự chứng nhận được liên kết bằng chứng; liên kết SV khai chỉ là đề xuất chờ GVHD."""
    pid = _pid(seeded)
    os_before = _row(client, pid, "AC5")["OS"]
    body = {"title": "ket_qua_tu_khai.md", "content": "Kết quả kiểm thử đạt yêu cầu của AC5.",
            "targets": [{"code": "AC5", "link_type": "satisfies", "rationale": "SV tự khai"}]}
    r = client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A))
    assert r.status_code == 200, r.text
    lk = next(x for x in client.get(f"{P}/{pid}/links").json()
              if x["method"] == "MANUAL" and x["link_type"] == "satisfies" and x["target"]["code"] == "AC5"
              and x["evidence"]["artifact"]["title"] == "ket_qua_tu_khai.md")
    assert lk["status"] == "PROPOSED" and lk["rationale"] == "SV tự khai"  # trạng thái chờ không ghi chết vào căn cứ
    assert _row(client, pid, "AC5")["OS"] == os_before  # liên kết chưa xác nhận không đổi OS

    denied = client.post(f"/api/links/{lk['id']}/review", json={"action": "confirm"}, headers=as_user(SV_A))
    assert denied.status_code == 403
    ok = client.post(f"/api/links/{lk['id']}/review", json={"action": "reject", "note": "chưa đủ"},
                     headers=as_user(GV))
    assert ok.status_code == 200 and ok.json()["link"]["status"] == "REJECTED"

    # Liên kết "liên quan" không phải căn cứ hoàn thành nên SV vẫn khai trực tiếp được
    ver = r.json()["version_id"]
    rel = client.post(f"{P}/{pid}/links", json={"version_id": ver, "target_code": "T6", "link_type": "relates_to",
                                                "rationale": "liên quan T6"}, headers=as_user(SV_A))
    assert rel.status_code == 200 and rel.json()["link"]["status"] == "CONFIRMED"


def test_student_cannot_remove_effective_evidence_link(client, seeded):
    """SV không gỡ được bằng chứng phản bác đang có hiệu lực, nhưng rút được liên kết còn chờ xác nhận."""
    pid = _pid(seeded)
    links = client.get(f"{P}/{pid}/links", params={"status": "CONFIRMED"}).json()
    for method in ("MANUAL", "RULE"):  # GVHD khai (AC6) và phép kiểm tự động sinh (AC4)
        lk = next(x for x in links if x["link_type"] == "violates" and x["method"] == method)
        r = client.post(f"/api/links/{lk['id']}/review", json={"action": "reject"}, headers=as_user(SV_A))
        assert r.status_code == 403, method
    after = client.get(f"{P}/{pid}/links", params={"status": "CONFIRMED"}).json()
    assert {x["id"] for x in after} == {x["id"] for x in links}

    body = {"title": "ghi_chu_ac5.md", "content": "Ghi chú về AC5.",
            "targets": [{"code": "AC5", "link_type": "supports", "rationale": "tự rút"}]}
    assert client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A)).status_code == 200
    own = next(x for x in client.get(f"{P}/{pid}/links").json() if x["rationale"] == "tự rút")
    r = client.post(f"/api/links/{own['id']}/review", json={"action": "reject"}, headers=as_user(SV_A))
    assert r.status_code == 200 and r.json()["link"]["status"] == "REJECTED"


def test_student_upload_does_not_feed_structured_checks(client, seeded):
    """SV nộp tệp trùng tên với tệp của phép kiểm: không tự sinh liên kết CONFIRMED, kết quả theo kho mã giữ nguyên."""
    pid = _pid(seeded)

    def checks():
        return {x["id"] for x in client.get(f"{P}/{pid}/links").json() if x["rule_code"] == "SC"}
    before, os_before = checks(), _row(client, pid, "AC4")["OS"]
    assert os_before["verification"] == "REFUTED"
    body = {"title": "results/metrics.csv", "content": "model,accuracy\nbaseline,0.95"}
    assert client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A)).status_code == 200
    assert checks() == before and _row(client, pid, "AC4")["OS"] == os_before

    # GVHD nộp đúng tệp đó thì phép kiểm dùng được
    assert client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(GV)).status_code == 200
    trusted = checks()
    assert trusted != before and _row(client, pid, "AC4")["OS"]["verification"] == "SUPPORTED"
    assert client.post(f"{P}/{pid}/uploads", json={**body, "content": "model,accuracy\nbaseline,0.10"},
                       headers=as_user(SV_A)).status_code == 200
    assert checks() == trusted and _row(client, pid, "AC4")["OS"]["verification"] == "SUPPORTED"


def test_student_upload_does_not_replace_lecturer_artifact(client, seeded):
    """SV nộp tệp trùng tên biên bản của GVHD: liên kết phản bác GVHD đã khai trên biên bản đó vẫn có hiệu lực."""
    pid = _pid(seeded)

    def manual():
        return next(x for x in client.get(f"{P}/{pid}/links").json() if x["method"] == "MANUAL"
                    and x["link_type"] == "violates" and x["target"]["code"] == "AC6" and not x["closed_at"])
    before, os_before = manual(), _row(client, pid, "AC6")["OS"]
    body = {"title": before["evidence"]["artifact"]["title"], "content": "Nội dung khác hẳn."}
    assert client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A)).status_code == 200
    after = manual()
    assert after["id"] == before["id"] and not after["needs_recheck"]
    assert _row(client, pid, "AC6")["OS"] == os_before


# ------------------------------------------------------------------ phát hiện và trạng thái
def test_finding_review_is_lecturer_only(client, seeded):
    pid = _pid(seeded)
    f = client.get(f"{P}/{pid}/signals").json()[0]
    body = {"review_state": "CONFIRMED", "decision": "DISCUSS", "note": "trao đổi tuần sau"}
    assert client.post(f"/api/signals/{f['id']}/review", json=body, headers=as_user(SV_B)).status_code == 403
    r = client.post(f"/api/signals/{f['id']}/review", json=body, headers=as_user(GV))
    assert r.status_code == 200, r.text
    assert any(d["signal_record_id"] == f["id"] for d in client.get(f"{P}/{pid}/decisions").json())


def test_state_review_on_current_os_state(client, seeded):
    os_state = _row(client, _pid(seeded), "T1")["OS"]
    r = client.post(f"/api/states/{os_state['id']}/review", json={"review": "CONFIRMED"}, headers=as_user(GV))
    assert r.status_code == 200, r.text
    assert client.post(f"/api/states/{os_state['id']}/review", json={"review": "CONFIRMED"},
                       headers=as_user(SV_A)).status_code == 403


def test_review_rejects_unknown_values(client, seeded):
    """Giá trị xem xét hoặc quyết định lạ bị từ chối và không đổi dữ liệu."""
    pid = _pid(seeded)
    f = client.get(f"{P}/{pid}/signals").json()[0]
    url, before = f"/api/signals/{f['id']}", client.get(f"/api/signals/{f['id']}").json()
    for body in ({"review_state": "ABC"}, {"review_state": "PENDING"}, {"review_state": "CONFIRMED", "decision": "ABC"}):
        r = client.post(f"{url}/review", json=body, headers=as_user(GV))
        assert r.status_code == 422, (body, r.text)
    assert client.get(url).json() == before

    os_state = _row(client, pid, "T1")["OS"]
    r = client.post(f"/api/states/{os_state['id']}/review", json={"review": "ABC"}, headers=as_user(GV))
    assert r.status_code == 422, r.text
    assert _row(client, pid, "T1")["OS"] == os_state


# ------------------------------------------------------------------ ảnh chụp
def test_snapshot_and_compare(client, seeded):
    pid = _pid(seeded)
    snaps = client.get(f"{P}/{pid}/snapshots").json()
    r = client.post(f"{P}/{pid}/snapshots", json={"note": "kiểm thử"}, headers=as_user(GV))
    assert r.status_code == 200, r.text
    new_id = r.json()["id"]
    cmp = client.get(f"{P}/{pid}/snapshots/compare", params={"a": snaps[0]["id"], "b": new_id}).json()
    assert cmp["changes"], "trạng thái phải thay đổi giữa ảnh chụp đầu và hiện tại"


def test_compare_refuses_snapshot_of_another_project(client, seeded):
    from app import models as m
    from app.core import now
    from app.db import SessionLocal

    pid = _pid(seeded)
    mine = client.get(f"{P}/{pid}/snapshots").json()[0]["id"]
    with SessionLocal() as db:
        other = m.Project(title="Đề tài khác", start_date=now(), end_date=now(), created_at=now(), owner_id=GV)
        db.add(other)
        db.flush()
        snap = m.StateSnapshot(project_id=other.id, taken_at=now(), trigger="on_demand", rule_version="thử",
                               state_ids=[], discrepancy_ids=[])
        db.add(snap)
        db.commit()
        oid, sid = other.id, snap.id
    try:
        assert client.get(f"{P}/{pid}/snapshots/compare", params={"a": mine, "b": sid}).status_code == 404
    finally:
        with SessionLocal() as db:
            db.delete(db.get(m.StateSnapshot, sid))
            db.flush()
            db.delete(db.get(m.Project, oid))
            db.commit()


# ------------------------------------------------------------------ độ phủ sản phẩm, biên bản họp
def test_coverage_lists_tasks_without_artifacts(client, seeded):
    pid = _pid(seeded)
    cov = client.get(f"{P}/{pid}/coverage").json()
    assert [x["code"] for x in cov["tasks_without_artifacts"]] == ["T5"]  # S2: T5 báo xong nhưng không có sản phẩm
    assert cov["tasks_without_artifacts"][0]["expected"] is True
    start = client.get(f"{P}/{pid}").json()["start_date"]
    early = client.get(f"{P}/{pid}/coverage", params={"at": start}).json()
    assert early["summary"]["tasks_without"] == early["summary"]["tasks"]


def test_meeting_minutes_upload_proposes_links_by_mention(client, seeded):
    pid = _pid(seeded)
    start = client.get(f"{P}/{pid}").json()["start_date"]
    body = {"title": "ghi_chu_hop_tuan_9.md", "type": "meeting_minutes", "occurred_at": start,
            "content": "# Họp tuần 9\n\nT5: đặc tả API phục vụ mô hình vẫn chưa có, nhóm chưa viết tài liệu nào.\n\n"
                       "Các việc khác giữ nguyên tiến độ.\n"}
    assert client.post(f"{P}/{pid}/uploads", json={**body, "type": "spreadsheet"}, headers=as_user(SV_A)).status_code == 422
    assert client.post(f"{P}/{pid}/uploads", json={**body, "occurred_at": "2999-01-01T00:00:00+00:00"},
                       headers=as_user(SV_A)).status_code == 422
    r = client.post(f"{P}/{pid}/uploads", json=body, headers=as_user(SV_A))
    assert r.status_code == 200, r.text
    assert r.json()["pipeline"]["mentions"] == 1
    links = [lk for lk in client.get(f"{P}/{pid}/links").json() if lk.get("rule_code") == "MN"]
    assert len(links) == 1
    lk = links[0]
    assert lk["status"] == "PROPOSED" and lk["target"]["code"] == "T5" and "mã T5" in lk["rationale"]
    assert lk["evidence"]["artifact"]["type"] == "meeting_minutes"
    assert lk["evidence"]["version"]["occurred_at"][:10] == start[:10]  # tính theo ngày họp
    rej = client.post(f"/api/links/{lk['id']}/review", json={"action": "reject", "note": ""}, headers=as_user(GV))
    assert rej.status_code == 200


def test_new_version_keeps_a_confirmed_mention_link(seeded):
    """Liên kết từ biên bản họp (MN) không chạy lại theo quy tắc: phiên bản mới phải giữ nó (chạy trong giao dịch rồi hoàn tác)."""
    from app import models as m
    from app.components import artifact_collector, trace_linker
    from app.components.plan_report_processor.report import _resolve_target
    from app.components.provenance import Run
    from app.core import now
    from app.db import SessionLocal

    pid = _pid(seeded)
    db = SessionLocal()
    try:
        run = Run(db, pid, "C1", "collect_test")
        ingest = lambda text, ver: artifact_collector.ingest_version(
            db, run, pid, source="upload", uri="upload:hop_thu.md", type_="meeting_minutes", title="hop_thu.md", content=text,
            version=ver, occurred_at=now())
        v1 = ingest("Thống nhất làm T5 trước.", "1")
        loc = {"excerpt": v1.content, "granularity": "file", "locator": {}, "content_hash": v1.content_hash}
        ev = trace_linker.evidence_for(db, run, v1, loc)
        lk = trace_linker.create_link(db, run, pid, "relates_to", ("evidence", ev.id), _resolve_target(db, pid, "T5"),
                                      status="CONFIRMED", method="RULE", rule_code="MN")
        db.flush()
        trace_linker.recheck_links(db, pid, [ingest("Thống nhất làm T5 trước. Bổ sung: chia việc lại.", "2")])
        assert lk.closed_at is None and lk.needs_recheck
    finally:
        db.rollback()
        db.close()


def test_issue_title_is_resolved_through_a_confirmed_alias(seeded):
    """Issue không ghi mã công việc: luật LR2 nhận ra qua bí danh đã xác nhận (chạy trong giao dịch rồi hoàn tác)."""
    from app.components import artifact_collector, trace_linker
    from app.components.plan_report_processor.aliases import add_alias, resolve_mention
    from app.components.plan_report_processor.report import _resolve_target
    from app.components.provenance import Run
    from app.core import now
    from app.db import SessionLocal

    pid = _pid(seeded)
    db = SessionLocal()
    try:
        text = "Script train baseline bị lỗi bộ nhớ"
        assert resolve_mention(db, pid, text)["best"] is None
        add_alias(db, pid, _resolve_target(db, pid, "T3"), "script train baseline", source="manual", method="MANUAL")
        assert resolve_mention(db, pid, text)["best"]["code"] == "T3"
        run = Run(db, pid, "C1", "collect_test")
        v = artifact_collector.ingest_version(db, run, pid, source="github", uri="issue:99", type_="issue", title=text,
                                              content="OOM khi huấn luyện", version="1", occurred_at=now())
        links = trace_linker.apply_identifier_rules(db, pid, [v])
        assert [(lk.rule_code, lk.target_type) for lk in links] == [("LR2", "task")]
    finally:
        db.rollback()
        db.close()


# ------------------------------------------------------------------ phát lại (chạy cuối)
def test_admin_reset_replays_scenario(client, seeded):
    assert client.post("/api/admin/reset", headers=as_user(SV_A)).status_code == 403
    r = client.post("/api/admin/reset", headers=as_user(GV))
    assert r.status_code == 200, r.text
    assert r.json()["project_id"]
    ev = client.get(f"{P}/{r.json()['project_id']}/evaluation").json()
    assert ev["passed"] == ev["total"]


def test_scope_time_is_vietnam_time(client, seeded):
    """“dữ liệu tới …” trong giới hạn của kết luận phải cùng múi giờ với phần còn lại của giao diện."""
    from datetime import datetime, timedelta, timezone

    f = client.get(f"/api/projects/{seeded['pid']}/signals").json()[0]
    p = client.get(f"/api/signals/{f['id']}").json()["package"]
    local = datetime.fromisoformat(p["generated_at"]).astimezone(timezone(timedelta(hours=7)))
    assert f"dữ liệu tới {local:%d/%m/%Y %H:%M}." in p["limits"][0]


def test_longest_name_wins_when_one_name_contains_another():
    """“Gán nhãn” nằm trong “Gán nhãn bộ kiểm thử”: nhắc tên dài thì không được hiểu là công việc tên ngắn."""
    from types import SimpleNamespace as NS

    from app.components.plan_report_processor.aliases import norm, resolve_mention

    objs = [{"type": "task", "id": i, "code": i, "text": t} for i, t in (("T1", "Gán nhãn"), ("T2", "Gán nhãn bộ kiểm thử tiếng Anh"))]
    rows = [NS(object_type="task", object_id=o["id"], alias=o["text"], alias_norm=norm(o["text"])) for o in objs]
    who = lambda text: resolve_mention(None, "p", text, ("task",), objects=objs, alias_rows=rows)["best"]["code"]
    assert who("Cần gán nhãn bộ kiểm thử tiếng Anh trước thứ sáu") == "T2"
    assert who("Cần gán nhãn trước thứ sáu") == "T1"
    assert who("Đã xong gán nhãn bộ kiểm thử tiếng Anh.") == "T2"  # dấu chấm cuối câu không phải một phần của tên
    assert who("Gán nhãn, sau đó gán nhãn bộ kiểm thử tiếng Anh") == "T1"  # nhắc cả hai: như trước, mã nhỏ hơn đứng trước


def test_names_that_differ_only_by_symbols_are_ambiguous():
    """“C++” và “C#” giống nhau sau khi chuẩn hóa: phải báo mơ hồ để không tự liên kết."""
    from types import SimpleNamespace as NS

    from app.components.plan_report_processor.aliases import norm, resolve_mention

    objs = [{"type": "task", "id": i, "code": i, "text": t} for i, t in (("T1", "Viết mô-đun C++"), ("T2", "Viết mô-đun C#"))]
    rows = [NS(object_type="task", object_id=o["id"], alias=o["text"], alias_norm=norm(o["text"])) for o in objs]
    assert resolve_mention(None, "p", "Viết mô-đun C# bị lỗi", ("task",), objects=objs, alias_rows=rows)["ambiguous"]
    assert norm("xem data/raw.csv, đạt 0.91.") == "xem data/raw.csv dat 0.91"
