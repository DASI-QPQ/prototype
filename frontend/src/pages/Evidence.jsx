import { Link, useParams } from "react-router-dom";
import { ActionNote, ErrorBox, LinkItem, LlmNotice, Loading, PageHead, api, useAction, useLoad, useQueryField } from "../components/ui";
import { useSession } from "../lib/session";
import { PROGRESS, date } from "../lib/vocab";
import { t } from "../lib/i18n";

const EVIDENCE_LINKS = ["supports", "refutes", "satisfies", "violates"];

const tabs = () => [
  { id: "queue", label: t("Chờ xem xét", "Awaiting review") },
  { id: "confirmed", label: t("Đang dùng", "In use") },
  { id: "rejected", label: t("Đã bác bỏ", "Rejected") },
  { id: "history", label: t("Toàn bộ lịch sử", "Full history") },
  { id: "uncovered", label: t("Chưa có sản phẩm", "No artifacts") },
];

/* stopped: còn sản phẩm chưa hỏi được LLM – không báo như đã xét hết */
const proposeResult = (r) => {
  const found = t(`Đã thêm ${r.proposed} đề xuất.`, `${r.proposed} suggestions added.`);
  if (!r.stopped) return found;
  return `${found} ${r.llm_status.ready
    ? t("Phần còn lại đang được xử lý tiếp, hãy xem lại sau ít phút.", "The rest is still being processed; check again in a few minutes.")
    : t("Chưa xét hết vì dịch vụ LLM không dùng được.", "Not everything was checked because the LLM service is unavailable.")}`;
};

export default function Evidence() {
  const { pid } = useParams();
  const { tick, refresh, role } = useSession();

  // LLR-04.6: liên kết làm căn cứ (ủng hộ/phản bác) chỉ GVHD xác nhận; SV chỉ rút được khi còn chờ xác nhận
  const supervisorOnly = (lk) => role !== "supervisor" && EVIDENCE_LINKS.includes(lk.link_type);
  const [requested, setTab] = useQueryField("tab", "queue");
  const tab = tabs().some((item) => item.id === requested) ? requested : "queue";
  const links = useLoad(() => api.get(`/projects/${pid}/links`, { include_closed: tab === "history" }), [pid, tab, tick]);
  const act = useAction(() => {
    links.reload();
    refresh();
  });
  const all = (links.data || []).filter((l) => l.link_type !== "reports_on");
  const shown = {
    queue: all.filter((l) => l.status === "PROPOSED" || (l.needs_recheck && l.status === "CONFIRMED")),
    confirmed: all.filter((l) => l.status === "CONFIRMED" && !l.needs_recheck),
    rejected: all.filter((l) => l.status === "REJECTED"),
    history: all,
    uncovered: [],
  }[tab];

  const review = (lk, action) => {
    const note = action === "reject" ? prompt(t("Lý do bác bỏ (không bắt buộc):", "Reason for rejection (optional):")) : "";
    if (note === null) return;
    const msg = { confirm: t("Đã xác nhận liên kết.", "Link confirmed."), reject: t("Đã bác bỏ liên kết.", "Link rejected."), reextract: t("Đã trích lại bằng chứng ở phiên bản mới nhất.", "Evidence re-extracted from the latest version.") }[action];
    act.run(() => api.post(`/links/${lk.id}/review`, { action, note: note || "" }), msg);
  };

  return (
    <div className="stack">
      <PageHead title={t("Liên kết bằng chứng", "Evidence links")} help={t(
              "Liên kết nối một đoạn trong sản phẩm với nhận định hoặc tiêu chí. Liên kết theo mã công việc và phép kiểm tự động được xác nhận ngay; liên kết do hệ thống đề xuất chỉ được dùng sau khi người xác nhận. Khi sản phẩm có phiên bản mới làm đổi đoạn trích, liên kết cần kiểm tra lại.",
              "A link connects a passage in an artifact to a claim or criterion. Links by task code and automated checks are confirmed immediately; links suggested by the system are only used after a person confirms them. When a new artifact version changes the excerpt, the link needs rechecking.",
            )}>
        <button onClick={() => act.run(() => api.post(`/projects/${pid}/links/propose`), proposeResult)} disabled={act.busy}>
          {t("Tìm thêm đề xuất", "Find more suggestions")}
        </button>
      </PageHead>
      <div className="tabs" role="tablist">
        {tabs().map((tb) => (
          <button key={tb.id} role="tab" aria-selected={tab === tb.id} className={tab === tb.id ? "on" : ""} onClick={() => setTab(tb.id)}>
            {tb.label}
            {tb.id === "queue" && links.data && tab === "queue" ? ` (${shown.length})` : ""}
          </button>
        ))}
      </div>
      <LlmNotice effect={t("Sản phẩm mới chưa được đề xuất liên kết theo nội dung; liên kết theo mã công việc và phép kiểm tự động vẫn hoạt động.", "New artifacts get no content-based link suggestions yet; links by task code and automated checks still work.")} />
      <ActionNote a={act} />
      <ErrorBox error={links.error} retry={links.reload} />
      {links.loading && !links.data && <Loading what={t("liên kết", "links")} />}
      {tab === "uncovered" && <Uncovered pid={pid} />}
      {tab !== "uncovered" && links.data && shown.length === 0 && (
        <div className="panel empty">{tab === "queue" ? t("Không còn liên kết nào chờ xem xét.", "No links awaiting review.") : t("Không có liên kết.", "No links.")}</div>
      )}
      {shown.length > 0 && (
        <div className="panel">
          {shown.map((lk) => (
            <LinkItem key={lk.id} pid={pid} lk={lk} actions={
              lk.closed_at ? <div className="small muted" style={{ marginTop: 6 }}>{t("Đã đóng – được thay bằng liên kết mới hơn.", "Closed – superseded by a newer link.")}</div> : (
                <div className="row tight" style={{ marginTop: 8 }}>
                  {lk.status === "PROPOSED" && !lk.needs_recheck && !supervisorOnly(lk) && <button className="ok" disabled={act.busy} onClick={() => review(lk, "confirm")}>{t("Xác nhận", "Confirm")}</button>}
                  {lk.status === "PROPOSED" && supervisorOnly(lk) && <span className="small muted">{t("Đang chờ giảng viên hướng dẫn xác nhận.", "Awaiting the supervisor's confirmation.")}</span>}
                  {lk.needs_recheck && !supervisorOnly(lk) && <button className="ok" disabled={act.busy} onClick={() => review(lk, "reextract")}>{t("Trích lại ở phiên bản mới", "Re-extract from new version")}</button>}
                  {lk.status === "CONFIRMED" && lk.needs_recheck && supervisorOnly(lk) && <span className="small muted">{t("Đang chờ giảng viên hướng dẫn kiểm tra lại.", "Awaiting the supervisor's recheck.")}</span>}
                  {(lk.status === "PROPOSED" || (lk.status === "CONFIRMED" && lk.method !== "RULE" && !supervisorOnly(lk))) && <button className="danger" disabled={act.busy} onClick={() => review(lk, "reject")}>{t("Bác bỏ", "Reject")}</button>}
                </div>
              )
            } />
          ))}
        </div>
      )}
    </div>
  );
}


function Uncovered({ pid }) {
  const { tick } = useSession();
  const cov = useLoad(() => api.get(`/projects/${pid}/coverage`), [pid, tick]);
  if (cov.error) return <ErrorBox error={cov.error} />;
  if (!cov.data) return <Loading what={t("độ phủ sản phẩm", "artifact coverage")} />;
  const { tasks_without_artifacts: tasks, criteria_without_artifacts: crits } = cov.data;
  const item = (x) => (
    <tr key={`${x.type}${x.id}`}>
      <td className="nowrap"><Link to={`/p/${pid}?obj=${x.type}:${x.id}`}><b>{x.code}</b></Link></td>
      <td>{x.label.replace(x.code, "").trim()}</td>
      <td className="small nowrap">{x.due ? t(`hạn ${date(x.due)}`, `due ${date(x.due)}`) : ""}</td>
      <td className="small">{PROGRESS[x.ES] || "–"} {t("theo kế hoạch", "per plan")}</td>
      <td>{x.expected && <span className={`chip ${x.overdue ? "high" : "warning"}`}>{x.overdue ? t("đã quá hạn", "overdue") : t("đáng lẽ đã bắt đầu", "should have started")}</span>}</td>
    </tr>
  );
  return (
    <div className="stack">
      <div className="panel stack-s">
        <h3>{t("Công việc chưa có sản phẩm", "Tasks without artifacts")} ({tasks.length})</h3>
        <p className="small muted">{t("Công việc chưa có sản phẩm nào được liên kết và xác nhận, kể cả qua tiêu chí của nó. Công việc đáng lẽ đã bắt đầu theo kế hoạch được đánh dấu.", "Tasks with no linked and confirmed artifact, including via their criteria. Tasks that should have started according to the plan are marked.")}</p>
        {tasks.length ? <table className="plain"><tbody>{tasks.map(item)}</tbody></table> : <p className="small muted">{t("Mọi công việc đều đã có sản phẩm.", "Every task has an artifact.")}</p>}
      </div>
      <div className="panel stack-s">
        <h3>{t("Tiêu chí chưa có bằng chứng", "Criteria without evidence")} ({crits.length})</h3>
        {crits.length ? <table className="plain"><tbody>{crits.map(item)}</tbody></table> : <p className="small muted">{t("Mọi tiêu chí đều đã có bằng chứng.", "Every criterion has evidence.")}</p>}
      </div>
    </div>
  );
}
