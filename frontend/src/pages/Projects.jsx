import { useState } from "react";
import { Icon } from "../components/icons";
import { Link } from "react-router-dom";
import { ErrorBox, Loading, VerChip, api, useLoad, useQueryField } from "../components/ui";
import { PROGRESS, ROLE, date } from "../lib/vocab";
import { t } from "../lib/i18n";
import { useSession } from "../lib/session";

export default function Projects() {
  const { me } = useSession();
  const { data, error, loading, reload } = useLoad(() => api.get("/projects"), [me?.id]);
  const [query, setQuery] = useQueryField("q");
  const shown = data?.filter((p) => [p.title, p.description, ...p.members.map((m) => m.user.full_name)]
    .join(" ").toLowerCase().includes(query.toLowerCase().trim()));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const reset = async () => {
    if (!confirm(t("Xóa toàn bộ dữ liệu hiện có và phát lại kịch bản 75 ngày? Thao tác mất khoảng 30 giây.", "Delete all existing data and replay the 75-day scenario? This takes about 30 seconds."))) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.post("/admin/reset");
      setMsg(t("Đã phát lại kịch bản.", "Scenario replayed."));
      reload();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <div className="page-intro">
        <div>
          <h1>{me?.role === "supervisee" ? t("Đề tài của bạn", "Your projects") : t("Đề tài đang hướng dẫn", "Projects you supervise")}</h1>
          <label className="search">
            <Icon name="search" /><input type="search" value={query} onChange={(e) => setQuery(e.target.value)}
              aria-label={t("Tìm đề tài", "Search projects")} placeholder={t("Tìm đề tài hoặc thành viên", "Search projects or members")} />
          </label>
        </div>
        <div className="spacer" />
        {me?.role === "supervisor" && (
          <button onClick={reset} disabled={busy}>{busy ? t("Đang phát lại…", "Replaying…") : t("Phát lại kịch bản mẫu", "Replay sample scenario")}</button>
        )}
      </div>
      {msg && <div className="notice">{msg}</div>}
      <ErrorBox error={error} retry={reload} />
      {loading && !data && <Loading what={t("đề tài", "projects")} />}
      {data?.length === 0 && <div className="panel empty">{t("Người dùng này chưa tham gia đề tài nào.", "This user is not a member of any project yet.")}</div>}
      {data?.length > 0 && !shown.length && <div className="panel empty">{t("Không tìm thấy đề tài.", "No projects found.")}</div>}
      <div className="project-cards">
        {shown?.map((p) => (
          <Link key={p.id} to={`/p/${p.id}`} className="panel project-card">
            <div className="row">
              <span className="metric-icon"><Icon name="overview" /></span>
              <span className="muted">{ROLE[p.members.find((m) => m.user.id === me?.id)?.role]}</span>
              <div className="spacer" /><Icon name="arrow" />
            </div>
            <h2>{p.title}</h2>
            <div className="row">
              {p.os && (
                <span className="row tight small">
                  {t("Theo bằng chứng:", "By evidence:")} <b>{PROGRESS[p.os.progress]}</b> <VerChip v={p.os.verification} short />
                </span>
              )}
            </div>
            <p className="muted">{p.description}</p>
            <div className="facts">
              <span>{date(p.start_date)} – {date(p.end_date)}</span>
            </div>
            <ul className="member-list">
              {p.members.map((m) => (
                <li key={m.user.id}><b>{m.user.full_name}</b> <span className="muted">{ROLE[m.role]}{m.user.id === p.owner.id ? t(", chủ đề tài", ", owner") : ""}</span></li>
              ))}
            </ul>
            <div className="tags">
              <span className={`tag${p.signals.high > 0 ? " hot" : ""}`}><b>{p.signals.high}</b>{t(" phát hiện cần xử lý, ", p.signals.high === 1 ? " finding to act on, " : " findings to act on, ")}<b>{p.signals.warning}</b>{t(" cảnh báo", p.signals.warning === 1 ? " warning" : " warnings")}</span>
              <span className="tag"><b>{p.discrepancies}</b>{t(" sai lệch giữa các góc nhìn", p.discrepancies === 1 ? " discrepancy between perspectives" : " discrepancies between perspectives")}</span>
              <span className="tag"><b>{p.proposed_links}</b>{t(" liên kết chờ xác nhận", p.proposed_links === 1 ? " link awaiting confirmation" : " links awaiting confirmation")}</span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
