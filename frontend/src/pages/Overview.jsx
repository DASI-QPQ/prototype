import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Icon } from "../components/icons";
import ObjectDrawer from "../components/ObjectDrawer";
import { ActionNote, DiscCell, ErrorBox, Lane, Loading, PageHead, SevChip, api, useAction, useLoad } from "../components/ui";
import { PERSPECTIVE, date, dateTime } from "../lib/vocab";
import { useSession } from "../lib/session";
import { t } from "../lib/i18n";

const DAY = 86400000;

function Scrubber({ timeline, at, setAt, mode, setMode }) {
  const start = new Date(timeline.start).getTime();
  const end = Date.now();
  const [val, setVal] = useState(at ? at.getTime() : end);
  useEffect(() => setVal(at ? at.getTime() : end), [at]); // eslint-disable-line
  const pct = (x) => ((new Date(x).getTime() - start) / (end - start)) * 100;
  const marks = timeline.points.filter((p) => ["ReportSubmitted", "MilestoneDue", "PlanChanged"].includes(p.kind));
  const commit = () => setAt(val >= end - DAY / 24 ? null : new Date(val));
  return (
    <div className="panel scrubber">
      <div className="row">
        <h3>{t("Xem lại theo thời gian", "Replay over time")}</h3>
        <div className="seg" role="group" aria-label={t("Cách xem", "View mode")}>
          <button className={mode === "known" ? "on" : ""} onClick={() => setMode("known")}>{t("Như đã biết lúc đó", "As known at the time")}</button>
          <button className={mode === "preview" ? "on" : ""} onClick={() => setMode("preview")}>{t("Tính lại theo thời điểm sự việc", "Recompute by event time")}</button>
        </div>
        <div className="spacer" />
        <b>{at ? dateTime(at) : t("Hiện tại", "Now")}</b>
        {at && <button className="ghost" onClick={() => setAt(null)}>{t("Về hiện tại", "Back to now")}</button>}
      </div>
      <div className="scrub-track">
        {marks.map((p, i) => {
          const x = pct(p.t);
          return x >= 0 && x <= 100 ? (
            <span key={i} className={`scrub-mark ${p.kind}`} style={{ left: `${x}%` }}
                  title={`${p.kind === "MilestoneDue" ? t("Hạn ", "Due ") + p.payload.code : p.kind === "ReportSubmitted" ? t("Nộp báo cáo", "Report submitted") : t("Kế hoạch thay đổi", "Plan changed")} – ${dateTime(p.t)}`} />
          ) : null;
        })}
        <input type="range" min={start} max={end} step={3600000} value={val} aria-label={t("Thời điểm xem", "Viewing time")}
               onChange={(e) => setVal(Number(e.target.value))} onMouseUp={commit} onTouchEnd={commit} onKeyUp={commit} />
      </div>
      <div className="scrub-legend">
        <span><i style={{ background: "var(--rs)" }} />{t("Nộp báo cáo", "Report submitted")}</span>
        <span><i style={{ background: "var(--es)", opacity: 0.5 }} />{t("Hạn mốc", "Milestone due")}</span>
        <span>{date(timeline.start)} → {t("hôm nay", "today")}</span>
      </div>
    </div>
  );
}

function Metric({ icon, label, value, active, onClick }) {
  return (
    <button className={"metric-card " + icon} onClick={onClick} aria-pressed={active} disabled={value == null}>
      <span className="metric-icon"><Icon name={icon} /></span>
      <span>{label}<strong>{value ?? "–"}</strong></span>
    </button>
  );
}

function visibleRows(rows, query, filter, folded, uncovered) {
  let hiddenDepth = Infinity;
  const result = [];
  rows.forEach((row, index) => {
    const key = row.type + ":" + row.id;
    if (row.depth <= hiddenDepth) hiddenDepth = Infinity;
    const parent = rows[index + 1]?.depth > row.depth;
    if (!query && !filter) {
      if (row.depth > hiddenDepth) return;
      if (parent && folded.has(key)) hiddenDepth = row.depth;
    }
    if (query && !(row.code + " " + row.label).toLowerCase().includes(query.toLowerCase())) return;
    if (filter === "uncovered") {
      if (row.type !== "task" || !uncovered.has(row.id)) return;
    } else if (filter === "INSUFFICIENT" || filter === "CONFLICTING" || filter === "REFUTED") {
      if (row.OS?.verification !== filter) return;
    } else if (filter && !Object.values(row.discrepancies).includes(filter)) return;
    result.push({ row, parent, key });
  });
  return result;
}

export default function Overview() {
  const { pid } = useParams();
  const { tick, refresh } = useSession();
  const [sp, setSp] = useSearchParams();
  const [at, setAt] = useState(null);
  const [mode, setMode] = useState("known");
  const [showTime, setShowTime] = useState(false);
  const timeline = useLoad(() => api.get(`/projects/${pid}/timeline`), [pid, tick]);
  const states = useLoad(
    () => api.get(`/projects/${pid}/states`, at ? { at: at.toISOString(), mode } : {}),
    [pid, at, mode, tick],
  );
  const findings = useLoad(() => api.get(`/projects/${pid}/signals`), [pid, tick]);
  const cov = useLoad(() => api.get(`/projects/${pid}/coverage`, at ? { at: at.toISOString() } : {}), [pid, at, tick]);
  const action = useAction(refresh);
  const query = sp.get("q") || "";
  const filter = sp.get("filter") || "";
  const [folded, setFolded] = useState(new Set());
  const update = (name, value) => {
    const params = new URLSearchParams(sp);
    if (value) params.set(name, value);
    else params.delete(name);
    setSp(params, { replace: name !== "obj" });
  };
  const choose = (value) => {
    const params = new URLSearchParams(sp);
    params.delete("q");
    if (filter === value) params.delete("filter");
    else params.set("filter", value);
    setSp(params);
  };
  const tasks = cov.data?.tasks_without_artifacts || [];
  const rows = visibleRows(states.data?.rows || [], query.trim(), filter, folded, new Set(tasks.map((item) => item.id)));
  // API đã sắp theo mức nghiêm trọng rồi đến thời điểm phát hiện mới nhất.
  const pending = findings.data?.filter((item) => item.review_state === "PENDING" && item.severity !== "info");
  const toggle = (key) => {
    const next = new Set(folded);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setFolded(next);
  };

  const sel = sp.get("obj");
  const [selType, selId] = sel ? sel.split(":") : [];
  const flagsByObj = useMemo(() => {
    const m = {};
    (findings.data || []).forEach((f) => {
      const k = `${f.object_type}:${f.object_id}`;
      (m[k] ||= []).push(f);
    });
    return m;
  }, [findings.data]);

  const counts = useMemo(() => {
    const c = { BEHIND: 0, AHEAD: 0 };
    (states.data?.rows || []).forEach((r) => Object.values(r.discrepancies).forEach((v) => v in c && c[v]++));
    return c;
  }, [states.data]);

  const recompute = () => action.run(() => api.post("/projects/" + pid + "/recompute"), t("Đã cập nhật trạng thái.", "States updated."));

  return (
    <div className="stack">
      <PageHead
        title={t("Tổng quan ba góc nhìn", "Three-perspective overview")}
        help={<>
          <p>{t(
            "Mỗi dòng là một phần của kế hoạch. Ba làn cho biết mức tiến triển theo kế hoạch, theo báo cáo của sinh viên và theo bằng chứng thu được. Chỉ làn bằng chứng có màu: xanh là có căn cứ, đỏ là bị bác bỏ, viền tím là mâu thuẫn.",
            "Each row is a part of the plan. The three lanes show progress according to the plan, to the student's reports, and to the collected evidence. Only the evidence lane is coloured: green is supported, red is refuted, a purple outline is conflicting.",
          )}</p>
          <p>{t(
            "Cột sai lệch chỉ ghi khi hai góc nhìn lệch nhau: “Báo cáo < Kế hoạch” nghĩa là báo cáo chậm hơn kế hoạch (đỏ), dấu > là nhanh hơn (xanh). “Khớp” là ba cặp đều khớp, “?” là còn cặp chưa so được.",
            "The discrepancy column only shows pairs that differ: “Report < Plan” means the report is behind the plan (red), > means ahead (blue). “Consistent” means all three pairs agree, “?” means some pair cannot be compared yet.",
          )}</p>
        </>}
      >
        <button className={showTime || at ? "on-toggle" : ""} aria-expanded={showTime || !!at} onClick={() => setShowTime((v) => !v)} disabled={!!at}>
          {t("Xem lại theo thời gian", "Replay over time")}
        </button>
        <button className="primary" onClick={recompute} disabled={action.busy || !!at}>{action.busy ? t("Đang tính…", "Computing…") : t("Tính lại ngay", "Recompute now")}</button>
      </PageHead>

      <ActionNote a={action} />
      <ErrorBox error={timeline.error} retry={timeline.reload} />
      {timeline.data && (showTime || at) && <Scrubber timeline={timeline.data} at={at} setAt={(time) => { setAt(time); if (mode === "preview" && filter === "uncovered") update("filter", null); }} mode={mode} setMode={(next) => { setMode(next); if (filter === "uncovered") update("filter", null); }} />}
      {at && (
        <div className={`time-banner ${mode === "preview" ? "preview" : ""}`}>
          {mode === "known"
            ? t(`Đang xem trạng thái như hệ thống đã biết lúc ${dateTime(at)} – lấy từ các State có hiệu lực tại thời điểm đó.`, `Viewing states as the system knew them at ${dateTime(at)} – taken from the States valid at that time.`)
            : t(`Bản xem tạm: tính lại tại ${dateTime(at)} từ mọi dữ liệu có thời điểm sự việc trước đó, kể cả dữ liệu được ghi nhận muộn. Không được lưu.`, `Temporary preview: recomputed at ${dateTime(at)} from all data with an earlier event time, including data recorded late. Not saved.`)}
        </div>
      )}

      <div className="metrics">
        {!at && <Metric icon="findings" label={t("Cần xem xét", "Pending review")} value={pending?.length}
                        onClick={() => update("review", sp.get("review") ? "" : "all")} active={sp.get("review") === "all"} />}
        {(!at || mode === "known") && <Metric icon="artifacts" label={t("Việc chưa có sản phẩm", "Tasks without artifacts")}
                value={cov.loading ? null : cov.data?.summary.tasks_without} onClick={() => choose("uncovered")} active={filter === "uncovered"} />}
        <Metric icon="behind" label={t("Cặp chậm hơn", "Pairs behind")} value={states.loading ? null : states.data && counts.BEHIND}
                onClick={() => choose("BEHIND")} active={filter === "BEHIND"} />
        <Metric icon="ahead" label={t("Cặp nhanh hơn", "Pairs ahead")} value={states.loading ? null : states.data && counts.AHEAD}
                onClick={() => choose("AHEAD")} active={filter === "AHEAD"} />
      </div>
      {!at && <ErrorBox error={findings.error} retry={findings.reload} />}
      <ErrorBox error={cov.error} retry={cov.reload} />
      {!at && pending && (
        <section className="panel flush priorities">
          <div className="toolbar">
            <h3>{t("Vấn đề cần kiểm tra", "Needs attention")}</h3>
            <Link to={"/p/" + pid + "/findings?review=pending"}>{t("Xem tất cả", "View all")} <Icon name="arrow" /></Link>
          </div>
          {!pending.length && <div className="empty">{t("Đã xem xét tất cả phát hiện.", "All findings reviewed.")}</div>}
          {pending.slice(0, sp.get("review") === "all" ? pending.length : 3).map((f) => (
            <Link className="issue" key={f.id} to={"/p/" + pid + "/findings/" + f.id}>
              <SevChip s={f.severity} />
              <code>{f.object?.code}</code><span>{f.title}</span>
              <small>{f.risk_flag} · {date(f.raised_at)}</small><Icon name="chevron" />
            </Link>
          ))}
        </section>
      )}
      <ErrorBox error={states.error} retry={states.reload} />
      <div className="panel flush">
        <div className="toolbar">
          <h3>{t("Đối chiếu trạng thái", "State comparison")}</h3>
          {!states.loading && states.data && <span className="muted">{t("Kế hoạch v", "Plan v")}{states.data.plan_version}</span>}
          <div className="spacer" />
          <label className="search"><Icon name="search" /><input type="search" placeholder={t("Tìm theo tên hoặc mã", "Search name or code")}
            aria-label={t("Tìm theo tên hoặc mã", "Search name or code")} value={query} onChange={(e) => update("q", e.target.value)} /></label>
          <select aria-label={t("Lọc trạng thái", "Filter states")} value={filter} onChange={(e) => update("filter", e.target.value)}>
            <option value="">{t("Mọi trạng thái", "All states")}</option>
            <option value="BEHIND">{t("Chậm hơn", "Behind")}</option>
            <option value="AHEAD">{t("Nhanh hơn", "Ahead")}</option>
            {(!at || mode === "known") && <option value="uncovered">{t("Chưa có sản phẩm", "No artifacts")}</option>}
            <option value="INSUFFICIENT">{t("Chưa đủ căn cứ", "Insufficient")}</option>
            <option value="CONFLICTING">{t("Mâu thuẫn", "Conflicting")}</option>
            <option value="REFUTED">{t("Bị bác bỏ", "Refuted")}</option>
          </select>
        </div>
        {filter === "uncovered" && !at && cov.data && <div className="coverage-note">
          {cov.data.summary.tasks_expected_without} {t("công việc theo kế hoạch đã đến lúc bắt đầu", "tasks should have started")} · <Link to={"/p/" + pid + "/evidence?tab=uncovered"}>{t("Xem chi tiết", "View details")}</Link>
        </div>}
        {states.loading && !states.data ? (
          <Loading what={t("trạng thái", "states")} />
        ) : !rows.length ? (
          <div className="empty">{t("Không có mục phù hợp.", "No matching items.")}</div>
        ) : (
          <div className="matrix-scroll" aria-busy={states.loading}>
            <table className="matrix">
              <thead>
                <tr>
                  <th>{t("Phần của kế hoạch", "Plan item")}</th>
                  <th className="es">{PERSPECTIVE.ES.short}</th>
                  <th className="rs">{PERSPECTIVE.RS.short}</th>
                  <th className="os">{PERSPECTIVE.OS.short}</th>
                  <th title={t("Kế hoạch↔Báo cáo, Kế hoạch↔Bằng chứng, Báo cáo↔Bằng chứng", "Plan↔Report, Plan↔Evidence, Report↔Evidence")}>{t("Sai lệch", "Discrepancy")}</th>
                  {!at && <th className="hide-sm">{t("Phát hiện", "Findings")}</th>}
                </tr>
              </thead>
              <tbody>
                {rows.map(({ row: r, parent, key: k }) => {
                  const fl = at ? [] : flagsByObj[k] || [];
                  return (
                    <tr key={k} className={sel === k ? "sel" : ""} onClick={() => update("obj", k)}
                        tabIndex={0} onKeyDown={(e) => {
                          if (e.target !== e.currentTarget || e.key !== "Enter") return;
                          e.preventDefault();
                          update("obj", k);
                        }}>
                      <td>
                        <div className={`obj d${r.depth} t-${r.type}`} style={{ paddingLeft: r.depth * 16 }}>
                          {parent && !query && !filter && (
                            <button className="ghost fold" aria-label={r.code} aria-expanded={!folded.has(k)}
                                    onClick={(event) => { event.stopPropagation(); toggle(k); }}><Icon name="chevron" /></button>
                          )}
                          <span className="code">{r.code}</span>
                          <span className="label">{r.type === "project" ? t("Toàn đề tài", "Whole project") : r.label.replace(r.code, "").trim()}
                            {r.due && r.type !== "criterion" && <span className="due">{t("hạn", "due")} {date(r.due)}</span>}
                          </span>
                        </div>
                      </td>
                      <td className="lanecell"><Lane p="ES" s={r.ES} /></td>
                      <td className="lanecell"><Lane p="RS" s={r.RS} /></td>
                      <td className="lanecell"><Lane p="OS" s={r.OS} /></td>
                      <td><DiscCell r={r.discrepancies} /></td>
                      {!at && <td className="hide-sm">
                        <div className="flags" title={fl.map((f) => `${f.risk_flag}: ${f.title}`).join("\n")}>
                          {fl.slice(0, 5).map((f) => <span key={f.id} className={`flag ${f.severity}`} />)}
                        </div>
                      </td>}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {selType && <ObjectDrawer pid={pid} type={selType} id={selId} key={sel} historical={!!at} onClose={() => update("obj", null)} />}
    </div>
  );
}
