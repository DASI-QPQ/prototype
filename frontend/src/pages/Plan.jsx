import { useParams } from "react-router-dom";
import { ErrorBox, Loading, PageHead, api, useLoad } from "../components/ui";
import { date, dateTime } from "../lib/vocab";
import { useSession } from "../lib/session";
import { t } from "../lib/i18n";

const CHECK_TEXT = {
  symbol_exists: (c) => t(`có ${c.symbol} trong ${c.path}`, `${c.symbol} exists in ${c.path}`),
  file_exists: (c) => t(`tồn tại tệp ${c.path}`, `file ${c.path} exists`),
  min_rows: (c) => t(`${c.path} có ít nhất ${c.min} dòng`, `${c.path} has at least ${c.min} rows`),
  metric_threshold: (c) => t(`${c.metric} trong ${c.path} ≥ ${c.min}`, `${c.metric} in ${c.path} ≥ ${c.min}`),
  test_pass: (c) => t(`kiểm thử ${c.test} chạy qua`, `test ${c.test} passes`),
};

export default function Plan() {
  const { pid } = useParams();
  const { tick, project } = useSession();
  const plan = useLoad(() => api.get(`/projects/${pid}/plan`), [pid, tick]);
  if (plan.error) return <ErrorBox error={plan.error} retry={plan.reload} />;
  if (!plan.data) return <Loading what={t("kế hoạch", "plan")} />;
  const spec = plan.data.spec;
  const name = (email) => project?.members.find((m) => m.user.email === email)?.user.full_name || email;
  return (
    <div className="stack">
      <PageHead title={t("Kế hoạch", "Plan")} help={t("Kế hoạch là nguồn của góc nhìn theo kế hoạch. Trạng thái trong quá khứ được tính theo phiên bản có hiệu lực tại thời điểm đó. Nguyên mẫu chỉ cho xem kế hoạch.",
        "The plan is the source of the expected perspective. Past states are computed from the version in effect at that time. The plan is read-only in this prototype.")} />

      <div className="split">
        <div className="panel">
          <h3>{t("Phiên bản", "Versions")}</h3>
          {[...plan.data.versions].reverse().map((v) => (
            <div key={v.id} style={{ marginTop: 8 }}><b>v{v.version_no}</b> {v.note || "–"}
              <div className="small muted">{t(`có hiệu lực từ ${dateTime(v.effective_from)}`, `in effect from ${dateTime(v.effective_from)}`)}</div>
            </div>
          ))}
          <hr />
          <h3>{t("Mục tiêu", "Goals")}</h3>
          {spec.goals.map((g) => <div key={g.code} style={{ marginTop: 8 }}><b>{g.code}</b> {g.description}</div>)}
        </div>
        <div className="stack">
          {spec.milestones.map((ms) => (
            <div key={ms.code} className="panel milestone">
              <div className="row"><h3>{ms.code} {ms.name}</h3><div className="spacer" /><span className="small muted">{t(`hạn ${date(ms.due)}, hướng tới ${ms.goals.join(", ")}`, `due ${date(ms.due)}, towards ${ms.goals.join(", ")}`)}</span></div>
              {spec.tasks.filter((tk) => tk.milestone === ms.code).map((tk) => (
                <div key={tk.code} className="ev">
                  <div className="ev-head"><b>{tk.code}</b> {tk.title}<div className="spacer" /><span className="small muted">{name(tk.assignee) || t("chưa giao", "unassigned")}{tk.due ? t(`, hạn ${date(tk.due)}`, `, due ${date(tk.due)}`) : ""}</span></div>
                  {tk.description && <div className="small muted">{tk.description}</div>}
                  {(tk.output_paths?.length > 0 || tk.depends_on?.length > 0) && (
                    <div className="small muted">
                      {tk.output_paths?.length > 0 && <>{t("Sản phẩm dự kiến:", "Expected artifacts:")} {tk.output_paths.join(", ")}. </>}
                      {tk.depends_on?.length > 0 && <>{t("Phụ thuộc:", "Depends on:")} {tk.depends_on.join(", ")}.</>}
                    </div>
                  )}
                  {tk.criteria.map((c) => (
                    <div key={c.code} className="small criterion">
                      <b>{c.code}</b> {c.description}
                      <span className="muted"> – {c.check ? `${t("kiểm tự động", "automated check")}: ${CHECK_TEXT[c.check.kind]?.(c.check) || c.check.kind}` : c.verification_method || t("kiểm bằng người", "manual check")}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
