import { useState } from "react";
import { useParams } from "react-router-dom";
import { ErrorBox, Loading, PageHead, api, useLoad } from "../components/ui";
import { dateTime } from "../lib/vocab";
import { t } from "../lib/i18n";

const fmt = (v) => (Array.isArray(v) ? v.map((x) => (Array.isArray(x) ? `(${x.join(", ")})` : x ?? "–")).join(", ") : v === null || v === undefined ? "–" : String(v));

export default function Evaluation() {
  const { pid } = useParams();
  const [run, setRun] = useState(0);
  const { data, error, loading } = useLoad(() => api.get(`/projects/${pid}/evaluation`), [pid, run]);
  const [open, setOpen] = useState({});

  return (
    <div className="stack">
      <PageHead title={t("Đánh giá trên kịch bản mẫu", "Evaluation on the sample scenario")} help={t(
              "Kết quả của hệ thống được so với kỳ vọng định trước cho kịch bản 75 ngày: tình huống minh họa của mô hình khái niệm, báo cáo không khớp kho mã, công việc thiếu sản phẩm, bằng chứng mâu thuẫn và bằng chứng thuộc phiên bản cũ. Nếu dữ liệu đã bị sửa sau khi phát lại, một số kiểm tra sẽ lệch.",
              "The system's output is compared with predefined expectations for the 75-day scenario: the conceptual model's illustrative case, reports that do not match the repository, tasks missing artifacts, conflicting evidence, and evidence from outdated versions. If data was changed after the replay, some checks will show mismatches.",
            )}>
        <button onClick={() => setRun((r) => r + 1)} disabled={loading}>{loading ? t("Đang chạy…", "Running…") : t("Chạy lại đánh giá", "Re-run evaluation")}</button>
      </PageHead>
      <ErrorBox error={error} />
      {loading && !data && <Loading what={t("kết quả đánh giá", "evaluation results")} />}
      {data && (
        <>
          <dl className="stat-row">
            <div><dt>{t("kiểm tra đạt", "checks passed")}</dt><dd>{data.passed}/{data.total}</dd><p>{t("Chạy lúc", "Run at")} {dateTime(data.evaluated_at)}</p></div>
            <div><dt>{t("độ phủ phát hiện kỳ vọng", "expected finding recall")}</dt><dd>{data.metrics.finding_recall ?? "–"}</dd></div>
            <div><dt>{t("độ chính xác đề xuất liên kết", "link proposal precision")}</dt><dd>{data.metrics.link_precision ?? "–"}</dd></div>
            <div><dt>{t("độ phủ phân rã nhận định", "claim decomposition recall")}</dt><dd>{data.metrics.decomposition_recall ?? "–"}</dd></div>
          </dl>
          {data.sections.map((s) => {
            const isOpen = open[s.id] ?? s.passed !== s.total;
            return (
              <div key={s.id} className="panel evaluation-group">
                <progress max={s.total || 1} value={s.passed} aria-label={s.name} />
                <div className="row" style={{ cursor: "pointer" }} onClick={() => setOpen({ ...open, [s.id]: !isOpen })}>
                  <h3>{s.id}. {s.name}</h3>
                  <span className={`chip ${s.passed === s.total ? "SUPPORTED" : "REFUTED"}`}>{s.passed}/{s.total}</span>
                  {s.metrics && <span className="small muted">{Object.entries(s.metrics).map(([k, v]) => `${k} = ${v}`).join(", ")}</span>}
                  <div className="spacer" />
                  <button className="ghost" aria-expanded={isOpen}>{isOpen ? t("Thu gọn", "Collapse") : t("Xem chi tiết", "Show details")}</button>
                </div>
                {isOpen && (
                  <table className="plain" style={{ marginTop: 10 }}>
                    <thead><tr><th>{t("Kiểm tra", "Check")}</th><th>{t("Kỳ vọng", "Expected")}</th><th>{t("Thực tế", "Actual")}</th><th /></tr></thead>
                    <tbody>
                      {s.checks.map((c) => (
                        <tr key={c.id} className={c.pass ? "" : "fail"}>
                          <td>{c.desc}</td>
                          <td className="small">{fmt(c.expected)}</td>
                          <td className="small">{fmt(c.actual)}</td>
                          <td>{c.pass ? t("Đạt", "Pass") : <b style={{ color: "var(--refuted)" }}>{t("Lệch", "Mismatch")}</b>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {isOpen && s.extra?.some((e) => e.unexpected.length) && (
                  <div className="small muted" style={{ marginTop: 10 }}>
                    {t(
                      "Phát hiện ngoài danh sách kỳ vọng (không tính là lỗi; cần giảng viên đánh giá tính hữu ích):",
                      "Findings outside the expected list (not counted as errors; the supervisor should judge their usefulness):",
                    )}
                    {s.extra.filter((e) => e.unexpected.length).map((e, i) => <div key={i}>{t("Ngày", "Day")} {e.at ?? t("hiện tại", "now")}: {e.unexpected.join(", ")}</div>)}
                  </div>
                )}
                {isOpen && s.proposals && (
                  <table className="plain" style={{ marginTop: 10 }}>
                    <thead><tr><th>{t("Sản phẩm", "Artifact")}</th><th>{t("Đích", "Target")}</th><th>{t("Quan hệ", "Relation")}</th><th>{t("Trạng thái", "Status")}</th><th>{t("Đúng nhãn", "Matches label")}</th></tr></thead>
                    <tbody>
                      {s.proposals.map((p) => (
                        <tr key={p.link_id}><td>{p.artifact}</td><td>{p.target}</td><td>{p.type}</td><td>{p.status}</td><td>{p.correct ? t("Đúng", "Correct") : t("Sai", "Wrong")}</td></tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            );
          })}
        </>
      )}
    </div>
  );
}
