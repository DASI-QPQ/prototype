import { useState } from "react";
import { Link, useNavigate, useParams, useLocation } from "react-router-dom";
import TraceGraph from "../components/TraceGraph";
import { ActionNote, ErrorBox, Lane, Loading, PageHead, PkgEvidence, SevChip, VerChip, api, useAction, useLoad, useQueryField } from "../components/ui";
import { DECISION, DISC, OBJ_TYPE, PAIR_LABEL, PERSPECTIVE, PROGRESS, REVIEW, dateTime } from "../lib/vocab";
import { useSession } from "../lib/session";
import { t } from "../lib/i18n";

export default function Findings() {
  const { pid, fid } = useParams();
  const nav = useNavigate();
  const location = useLocation();
  const { tick } = useSession();
  const [review] = useQueryField("review", "open");
  const [severity] = useQueryField("severity", "alerts");
  const showResolved = review === "all" || review === "resolved";
  const list = useLoad(() => api.get(`/projects/${pid}/signals`, { include_resolved: showResolved }), [pid, showResolved, tick]);
  const items = (list.data || []).filter((f) => {
    if (review === "pending" && f.review_state !== "PENDING") return false;
    if (review === "resolved" && !f.resolved_at) return false;
    if (severity === "alerts") return f.severity !== "info";
    return severity === "all" || severity === f.severity;
  });
  // Mục tự chọn mà vừa được xem xét có thể rời bộ lọc (Chờ xem xét): giữ nó mở để người xem thấy kết quả.
  const [held, setHeld] = useState(null);
  const current = fid || (held?.at === location.key ? held.id : items[0]?.id);
  const select = (id) => nav({ pathname: "/p/" + pid + "/findings/" + id, search: location.search });
  const change = (name, value) => {
    const params = new URLSearchParams(location.search);
    params.set(name, value);
    nav({ pathname: "/p/" + pid + "/findings", search: params.toString() }, { replace: true });
  };

  return (
    <div className="stack">
      <PageHead title={t("Phát hiện", "Findings")} help={t(
              "Bộ quy tắc giám sát đọc trạng thái ba góc nhìn và kết quả kiểm chứng để chỉ ra chỗ cần chú ý. Mỗi phát hiện kèm căn cứ, giới hạn và đề xuất; giảng viên là người quyết định.",
              "The monitoring rules read the three-perspective states and verification results to point out what needs attention. Each finding comes with its basis, limits and a recommendation; the supervisor makes the decision.",
            )} />
      <div className="split">
        <div className="panel flush sticky">
          <div className="row list-head">
            <select aria-label={t("Mức độ", "Severity")} value={severity} onChange={(e) => change("severity", e.target.value)}>
              <option value="alerts">{t("Cần chú ý", "Alerts")}</option>
              <option value="high">{t("Cần xử lý", "Action needed")}</option>
              <option value="warning">{t("Cảnh báo", "Warnings")}</option>
              <option value="info">{t("Thông tin", "Information")}</option>
              <option value="all">{t("Mọi mức độ", "All levels")}</option>
            </select>
            <select aria-label={t("Xử lý", "Review status")} value={review} onChange={(e) => change("review", e.target.value)}>
              <option value="open">{t("Đang mở", "Open")}</option>
              <option value="pending">{t("Chờ xem xét", "Pending review")}</option>
              <option value="resolved">{t("Đã khép", "Resolved")}</option>
              <option value="all">{t("Tất cả", "All")}</option>
            </select>
          </div>
          <ErrorBox error={list.error} retry={list.reload} />
          {list.loading && !list.data && <Loading />}
          {list.data && items.length === 0 && <div className="empty">{t("Không có phát hiện nào cần chú ý.", "No findings need attention.")}</div>}
          <ul className="list" style={{ maxHeight: "70vh", overflowY: "auto" }}>
            {items.map((f) => (
              <li key={f.id} className={String(current) === String(f.id) ? "sel" : ""} onClick={() => select(f.id)}
                  tabIndex={0} onKeyDown={(e) => e.key === "Enter" && select(f.id)}>
                <div className="row tight">
                  <SevChip s={f.severity} />
                  <div className="spacer" />
                  {f.review_state !== "PENDING" && <span className="muted small">{REVIEW[f.review_state]}</span>}
                  {f.resolved_at && <span className="muted small">{t("Đã khép", "Resolved")}</span>}
                </div>
                <div className="li-title">{f.title}</div>
                <div className="muted small">{f.object?.label || f.object?.code} · {f.risk_flag}</div>
              </li>
            ))}
          </ul>
        </div>
        <div>{current ? <FindingDetail pid={pid} fid={current} key={current} onReview={() => setHeld({ at: location.key, id: current })} /> : null}</div>
      </div>
    </div>
  );
}

function FindingDetail({ pid, fid, onReview }) {
  const { role, refresh, tick } = useSession();
  const { data: f, error, loading, reload } = useLoad(() => api.get(`/signals/${fid}`), [fid, tick]);
  const [showTrace, setShowTrace] = useState(false);
  const trace = useLoad(() => (showTrace ? api.get(`/signals/${fid}/trace`) : Promise.resolve(null)), [fid, showTrace]);
  const [decision, setDecision] = useState("DISCUSS");
  const [note, setNote] = useState("");
  const act = useAction(() => {
    reload();
    refresh();
  });

  const review = (body, msg) => {
    onReview();
    return act.run(() => api.post(`/signals/${fid}/review`, { note, ...body }), msg);
  };

  if (error) return <ErrorBox error={error} />;
  if (loading && !f) return <Loading what={t("phát hiện", "finding")} />;
  const pkg = f.package;
  const sb = pkg.state_basis;
  const eb = pkg.evidence_basis;
  return (
    <div className="stack">
      <div className="panel">
        <div className="row">
          <SevChip s={f.severity} />
          <span className="muted small">{t("Quy tắc", "Rule")} {pkg.rule.code} ({pkg.rule.version}) – {t("nguồn", "source")} {pkg.rule.source}</span>
          <div className="spacer" />
          <span className="muted small">{t("Nêu lúc", "Raised")} {dateTime(f.raised_at)}{f.resolved_at ? t(`, khép lúc ${dateTime(f.resolved_at)}`, `, resolved ${dateTime(f.resolved_at)}`) : ""}</span>
        </div>
        <h2 style={{ marginTop: 10 }}>{f.title}</h2>
        <div style={{ marginTop: 4 }}>
          {OBJ_TYPE[pkg.object.type]}{" "}
          <Link to={`/p/${pid}?obj=${pkg.object.type}:${pkg.object.id}`}><b>{pkg.object.code}</b> {pkg.object.label.replace(pkg.object.code, "")}</Link>
        </div>
        <hr />
        <h4>{t("Đề xuất", "Recommendation")}</h4>
        <p style={{ marginTop: 4 }}>{pkg.suggested_action}</p>
        {f.llm_interpretation && <div className="notice suggest small">{f.llm_interpretation}</div>}
      </div>

      <div className="panel">
        <div className="panel-head"><h3>{t("Căn cứ trạng thái", "State basis")}</h3></div>
        <div className="grid-2" style={{ gridTemplateColumns: "repeat(3, minmax(0,1fr))" }}>
          {["ES", "RS", "OS"].map((p) => (
            <div key={p} className={`persp ${p}`}>
              <h4>{PERSPECTIVE[p].long}</h4>
              <div style={{ margin: "6px 0" }}>
                <Lane p={p} s={{ progress: sb[p], verification: p === "OS" ? sb.verification : null, reason: sb.reason }} />
              </div>
              <div className="small muted">
                {t("Quy tắc", "Rule")} {sb.states[p].rule}{sb.states[p].note ? ` – ${sb.states[p].note}` : ""}{" "}
                <Link to={`/p/${pid}/trace/state/${sb.states[p].id}`}>{t("Truy vết", "Trace")}</Link>
              </div>
            </div>
          ))}
        </div>
        <div className="row small" style={{ marginTop: 12, gap: 20 }}>
          {Object.entries(sb.discrepancies).map(([pair, d]) => (
            <span key={pair}>{PAIR_LABEL[pair]}: <b>{DISC[d.result]}</b></span>
          ))}
          {pkg.signals.overdue && <span className="chip warning">{t("Đã quá hạn", "Overdue")}</span>}
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h3>{t("Căn cứ bằng chứng", "Evidence basis")}</h3></div>
        {eb.claims.length > 0 && (
          <>
            <h4>{t("Nhận định của sinh viên", "Student claims")}</h4>
            {eb.claims.map((c) => (
              <div key={c.atomic_claim_id} className="ev">
                <div className="ev-head">
                  <VerChip v={c.verification} reason={c.reason} />
                  <span>“{c.text}”</span>
                </div>
                <div className="ev-meta">{c.period}, {t("nói về", "about")} {c.target}, {t("báo cáo mức", "reported as")} {PROGRESS[c.reported_progress] || "–"}</div>
                {c.rationale && <div className="small">{c.rationale}</div>}
              </div>
            ))}
            <hr />
          </>
        )}
        {eb.supporting.length > 0 && <><h4>{t("Ủng hộ", "Supporting")}</h4><PkgEvidence pid={pid} items={eb.supporting} /></>}
        {eb.refuting.length > 0 && <><h4 style={{ marginTop: 12 }}>{t("Bác bỏ", "Refuting")}</h4><PkgEvidence pid={pid} items={eb.refuting} kind="refute" /></>}
        {eb.related.length > 0 && <><h4 style={{ marginTop: 12 }}>{t("Sản phẩm liên quan", "Related artifacts")}</h4><PkgEvidence pid={pid} items={eb.related} /></>}
        {eb.pending_or_recheck.length > 0 && (
          <><h4 style={{ marginTop: 12 }}>{t("Chưa dùng được (chờ xác nhận hoặc cần kiểm tra lại)", "Not usable yet (awaiting confirmation or needs recheck)")}</h4><PkgEvidence pid={pid} items={eb.pending_or_recheck} kind="pending" /></>
        )}
        {eb.missing.length > 0 && <div className="notice" style={{ marginTop: 12 }}>{t("Chưa có bằng chứng cho:", "No evidence yet for:")} <b>{eb.missing.join(", ")}</b></div>}
        {!eb.supporting.length && !eb.refuting.length && !eb.related.length && !eb.pending_or_recheck.length && (
          <p className="muted">{t("Không có bằng chứng nào được liên kết.", "No evidence is linked.")}</p>
        )}
      </div>

      <div className="panel">
        <div className="panel-head"><h3>{t("Giới hạn của kết luận", "Limits of the conclusion")}</h3></div>
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {pkg.limits.map((l, i) => <li key={i} className="small" style={{ marginTop: 4 }}>{l}</li>)}
        </ul>
      </div>

      <div className="panel">
        <div className="panel-head">
          <h3>{t("Chuỗi truy vết", "Trace chain")}</h3>
          <span className="small muted">{t("Phát hiện → quy tắc → trạng thái → kiểm chứng → bằng chứng → phiên bản sản phẩm → tác nhân", "Finding → rule → state → verification → evidence → artifact version → agent")}</span>
          <div className="spacer" />
          <button onClick={() => setShowTrace((s) => !s)}>{showTrace ? t("Ẩn đồ thị", "Hide graph") : t("Hiện đồ thị", "Show graph")}</button>
        </div>
        {showTrace && (trace.data ? <div style={{ marginTop: 12 }}><TraceGraph pid={pid} graph={trace.data} /></div> : <Loading what={t("đồ thị", "graph")} />)}
      </div>

      <div className="panel">
        <div className="panel-head"><h3>{t("Xem xét của giảng viên", "Supervisor review")}</h3></div>
        <p className="small muted">
          {t("Trạng thái hiện tại:", "Current status:")} <b>{REVIEW[f.review_state]}</b>
          {f.reviewed_by_name ? ` – ${f.reviewed_by_name}, ${dateTime(f.reviewed_at)}` : ""}
          {f.reviewer_note ? `: “${f.reviewer_note}”` : ""}
        </p>
        {f.decisions.map((d) => (
          <div key={d.id} className="small">{t("Quyết định:", "Decision:")} <b>{DECISION[d.decision]}</b> – {d.by}, {dateTime(d.decided_at)}{d.note ? `: “${d.note}”` : ""}</div>
        ))}
        {role === "supervisor" && !f.resolved_at && (
          <div className="stack-s" style={{ marginTop: 12 }}>
            <div className="row">
              <label className="field">{t("Quyết định", "Decision")}
                <select value={decision} onChange={(e) => setDecision(e.target.value)}>
                  {Object.entries(DECISION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <label className="field" style={{ flex: 1 }}>{t("Ghi chú", "Note")}
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("Ví dụ: hẹn trao đổi trong buổi họp tuần sau", "E.g. discuss at next week's meeting")} />
              </label>
            </div>
            <div className="row tight">
              <button className="ok" disabled={act.busy} onClick={() => review({ review_state: "CONFIRMED", decision }, t("Đã xác nhận phát hiện và ghi quyết định.", "Finding confirmed and decision recorded."))}>{t("Xác nhận phát hiện", "Confirm finding")}</button>
              <button className="danger" disabled={act.busy} onClick={() => review({ review_state: "REJECTED", decision: "DISMISS" }, t("Đã bác bỏ phát hiện.", "Finding rejected."))}>{t("Bác bỏ phát hiện", "Reject finding")}</button>
            </div>
          </div>
        )}
        {role !== "supervisor" && <p className="small muted">{t("Chỉ giảng viên hướng dẫn xác nhận hoặc bác bỏ phát hiện.", "Only the supervisor can confirm or reject findings.")}</p>}
        <ActionNote a={act} />
        {f.history.length > 0 && (
          <div className="small muted" style={{ marginTop: 12 }}>
            {t("Cùng quy tắc trên đối tượng này trước đây:", "Same rule on this object previously:")} {f.history.map((h) => <Link key={h.id} to={`/p/${pid}/findings/${h.id}`} style={{ marginRight: 8 }}>{dateTime(h.raised_at)}</Link>)}
          </div>
        )}
      </div>
    </div>
  );
}
