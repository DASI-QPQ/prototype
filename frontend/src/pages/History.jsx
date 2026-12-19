import { Fragment, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ActionNote, ErrorBox, Lane, Loading, PageHead, api, useAction, useLoad, useQueryField } from "../components/ui";
import { EVENT, PERSPECTIVE, date, dateTime } from "../lib/vocab";
import { localize, t } from "../lib/i18n";
import { useSession } from "../lib/session";

const TRIGGER = localize({
  report: ["Nộp báo cáo", "Report submitted"],
  milestone_due: ["Đến hạn mốc", "Milestone due"],
  periodic: ["Định kỳ", "Periodic"],
  on_demand: ["Theo yêu cầu", "On demand"],
});

export default function History() {
  const { pid } = useParams();
  const { tick } = useSession();
  const [tab, setTab] = useQueryField("tab", "snap");
  return (
    <div className="stack">
      <PageHead title={t("Lịch sử và nguồn gốc", "History and provenance")} help={t(
            "Ảnh chụp trạng thái là bản ghi bất biến tại các thời điểm quan trọng. Nhật ký sự kiện chỉ ghi thêm, kèm lần chạy và tác nhân đã tạo ra từng thay đổi.",
            "State snapshots are immutable records taken at key moments. The event log is append-only and records the run and agent behind each change.",
          )}>
        <a className="btn" href={`/api/projects/${pid}/prov`} download={`egrs-project-${pid}-prov.json`}>{t("Xuất PROV-JSON", "Export PROV-JSON")}</a>
      </PageHead>
      <div className="tabs">
        <button className={tab === "snap" ? "on" : ""} onClick={() => setTab("snap")}>{t("Ảnh chụp trạng thái", "State snapshots")}</button>
        <button className={tab === "events" ? "on" : ""} onClick={() => setTab("events")}>{t("Nhật ký sự kiện", "Event log")}</button>
      </div>
      {tab === "snap" ? <Snapshots pid={pid} tick={tick} /> : <Events pid={pid} tick={tick} />}
    </div>
  );
}

function Snapshots({ pid, tick }) {
  const snaps = useLoad(() => api.get(`/projects/${pid}/snapshots`), [pid, tick]);
  const [a, setA] = useState(null);
  const [b, setB] = useState(null);
  useEffect(() => {
    if (snaps.data?.length >= 2 && !a) {
      setA(snaps.data[snaps.data.length - 2].id);
      setB(snaps.data[snaps.data.length - 1].id);
    }
  }, [snaps.data]); // eslint-disable-line
  const cmp = useLoad(() => (a && b ? api.get(`/projects/${pid}/snapshots/compare`, { a, b }) : Promise.resolve(null)), [pid, a, b]);
  const act = useAction(() => snaps.reload());
  const label = (s) => `${dateTime(s.taken_at)} – ${TRIGGER[s.trigger] || s.trigger}${s.note ? ` (${s.note})` : ""}`;

  return (
    <div className="split">
      <div className="panel flush">
        <div className="row" style={{ padding: "12px 16px" }}>
          <h3>{t("Ảnh chụp", "Snapshots")}</h3><div className="spacer" />
          <button disabled={act.busy} onClick={() => act.run(() => api.post(`/projects/${pid}/snapshots`, { note: "Chụp thủ công" }), t("Đã chụp trạng thái hiện tại.", "Current state captured."))}>{t("Chụp ngay", "Take snapshot")}</button>
        </div>
        <ActionNote a={act} />
        {!snaps.data && <Loading />}
        <ul className="list">
          {[...(snaps.data || [])].reverse().map((s) => (
            <li key={s.id} className={s.id === a || s.id === b ? "sel" : ""}>
              <div>{label(s)}</div>
              <div className="row tight small" style={{ marginTop: 4 }}>
                <span className="muted">{t(`${s.n_states} trạng thái, quy tắc ${s.rule_version}`, `${s.n_states} ${s.n_states === 1 ? "state" : "states"}, rules ${s.rule_version}`)}</span>
                <div className="spacer" />
                <button className="ghost" onClick={() => setA(s.id)}>{t("Đặt làm mốc A", "Set as A")}</button>
                <button className="ghost" onClick={() => setB(s.id)}>{t("Đặt làm mốc B", "Set as B")}</button>
              </div>
            </li>
          ))}
        </ul>
      </div>
      <div className="panel">
        <h3>{t("Khác biệt từ A sang B", "Changes from A to B")}</h3>
        <ErrorBox error={cmp.error} />
        {cmp.data && (
          <>
            <p className="small muted" style={{ marginTop: 4 }}>A: {label(cmp.data.a)}<br />B: {label(cmp.data.b)}</p>
            {cmp.data.changes.length === 0 && <p className="muted">{t("Không có trạng thái nào thay đổi.", "No states changed.")}</p>}
            <table className="plain">
              <thead><tr><th>{t("Phần kế hoạch", "Plan item")}</th><th>{t("Góc nhìn", "Perspective")}</th><th>{t("Tại A", "At A")}</th><th>{t("Tại B", "At B")}</th></tr></thead>
              <tbody>
                {cmp.data.changes.map((c, i) => (
                  <tr key={i}>
                    <td><Link to={`/p/${pid}?obj=${c.type}:${c.id}`}><b>{c.code}</b></Link></td>
                    <td><span className={`chip ${c.perspective}`}>{PERSPECTIVE[c.perspective].short}</span></td>
                    <td style={{ minWidth: 150 }}><Lane p={c.perspective} s={c.from} /></td>
                    <td style={{ minWidth: 150 }}><Lane p={c.perspective} s={c.to} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </div>
  );
}

function Events({ pid, tick }) {
  const [type, setType] = useQueryField("type");
  const ev = useLoad(() => api.get(`/projects/${pid}/events`, { type, limit: 400 }), [pid, type, tick]);
  return (
    <div className="stack-s">
      <div className="row">
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label={t("Loại sự kiện", "Event type")}>
          <option value="">{t("Mọi sự kiện", "All events")}</option>
          {Object.entries(EVENT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <span className="small muted">{t(
          "Thời điểm sự việc và thời điểm ghi nhận được lưu riêng; chênh lệch cho thấy dữ liệu đến muộn.",
          "When something happened and when it was recorded are stored separately; a gap means the data arrived late.",
        )}</span>
      </div>
      <ErrorBox error={ev.error} retry={ev.reload} />
      {ev.data?.length === 0 && <div className="empty">{t("Chưa có sự kiện.", "No events yet.")}</div>}
      {ev.loading && !ev.data && <Loading what={t("sự kiện", "events")} />}
      <div className="panel flush">
        <table className="plain">
          <thead><tr><th>{t("Ghi nhận", "Recorded")}</th><th>{t("Xảy ra", "Occurred")}</th><th>{t("Sự kiện", "Event")}</th><th>{t("Tác nhân", "Agent")}</th><th>{t("Chi tiết", "Details")}</th></tr></thead>
          <tbody>
            {ev.data?.map((e, index) => {
              const day = date(e.recorded_at);
              const late = new Date(e.recorded_at) - new Date(e.occurred_at) > 3600000;
              return (
                <Fragment key={e.id}>
                {(!index || date(ev.data[index - 1].recorded_at) !== day) && <tr className="day"><th colSpan={5}>{day}</th></tr>}
                <tr>
                  <td className="small nowrap">{dateTime(e.recorded_at)}</td>
                  <td className="small nowrap" style={late ? { color: "var(--rs)", fontWeight: 600 } : undefined}>{dateTime(e.occurred_at)}</td>
                  <td>{EVENT[e.type] || e.type}</td>
                  <td className="small">
                    {e.activity ? <Link to={`/p/${pid}/trace/activity/${e.activity.id}`}>{e.activity.agent}</Link> : "–"}
                    {e.activity?.plan && <div className="muted">{e.activity.plan}</div>}
                  </td>
                  <td className="small muted" style={{ maxWidth: 420 }}>{summarize(e)}</td>
                </tr>
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function summarize(e) {
  const p = e.payload || {};
  switch (e.type) {
    case "ArtifactVersionCollected": return `${p.uri} @ ${String(p.version).slice(0, 10)}`;
    case "StateChanged": return t(`${p.count} trạng thái đổi (${p.cause})`, `${p.count} ${p.count === 1 ? "state" : "states"} changed (${p.cause})`);
    case "VerificationCompleted": return t(`nhận định #${p.atomic_claim_id}: ${p.verdict}`, `claim #${p.atomic_claim_id}: ${p.verdict}`);
    case "SignalRaised": return t(`${p.created?.length || 0} phát hiện mới, ${p.resolved} khép`, `${p.created?.length || 0} new, ${p.resolved} resolved`);
    case "LinkProposed": case "LinkConfirmed": return t(`${p.type || ""} ${p.method || ""} liên kết #${p.link_id}`, `${p.type || ""} ${p.method || ""} link #${p.link_id}`);
    case "ReportSubmitted": return t(`báo cáo #${p.report_id}, ${p.claims} câu nhận định`, `report #${p.report_id}, ${p.claims} ${p.claims === 1 ? "claim" : "claims"}`);
    case "PlanChanged": return t(`phiên bản ${p.plan_version}`, `version ${p.plan_version}`);
    case "SnapshotTaken": return TRIGGER[p.trigger] || p.trigger;
    default: return JSON.stringify(p).slice(0, 120);
  }
}
