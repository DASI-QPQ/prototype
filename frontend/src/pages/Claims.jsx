import { Fragment, useState } from "react";
import { useParams } from "react-router-dom";
import { ActionNote, ErrorBox, LlmNotice, Loading, ObjLink, PageHead, VerChip, api, useAction, useLoad } from "../components/ui";
import { CONF, PROGRESS, dateTime } from "../lib/vocab";
import { useSession } from "../lib/session";
import { t } from "../lib/i18n";

export default function Claims() {
  const { pid } = useParams();
  const { role, tick } = useSession();
  const reports = useLoad(() => api.get(`/projects/${pid}/reports`), [pid, tick]);
  const evs = useLoad(() => api.get(`/projects/${pid}/verifications`), [pid, tick]);
  const evById = {};
  (evs.data || []).forEach((v) => (evById[v.id] = v));

  return (
    <div className="stack">
      <PageHead title={t("Báo cáo và kiểm chứng", "Reports and verification")} help={t(
              "Mỗi báo cáo được tách thành các nhận định nguyên tử, gắn vào phần kế hoạch mà nó nói tới, rồi được đối chiếu với bằng chứng. Thiếu bằng chứng chỉ có nghĩa là chưa đủ căn cứ, không có nghĩa là báo cáo sai.",
              "Each report is split into atomic claims, attached to the plan item it refers to, then checked against the evidence. Missing evidence only means there is not enough basis yet, not that the report is wrong.",
            )} />
      {role === "supervisee" && <NewReport pid={pid} onDone={reports.reload} />}
      <ErrorBox error={reports.error} />
      {reports.loading && !reports.data && <Loading what={t("báo cáo", "reports")} />}
      {reports.data?.length === 0 && <div className="panel empty">{t("Chưa có báo cáo nào.", "No reports yet.")}</div>}
      {reports.data?.map((r) => (
        <div key={r.id} className="panel">
          <div className="row">
            <h3>{r.period}</h3>
            <span className="muted small">{r.author}, {t("nộp", "submitted")} {dateTime(r.submitted_at)}</span>
          </div>
          <blockquote style={{ margin: "10px 0", paddingLeft: 12, borderLeft: "3px solid var(--rs)", color: "var(--ink-2)", whiteSpace: "pre-wrap" }}>{r.content}</blockquote>
          <table className="plain">
            <thead>
              <tr><th>{t("Nhận định nguyên tử", "Atomic claim")}</th><th>{t("Nói về", "About")}</th><th>{t("Mức báo cáo", "Reported level")}</th><th>{t("Kết quả kiểm chứng", "Verification result")}</th></tr>
            </thead>
            <tbody>
              {r.claims.flatMap((c) => c.atomic).map((a) => {
                const v = a.verification;
                const full = v && evById[v.id];
                return (
                  <tr key={a.id}>
                    <td>“{a.text}”{a.claim_type === "result" && <span className="chip link" style={{ marginLeft: 6 }}>{t("kết quả định lượng", "quantitative result")}</span>}</td>
                    <td><ObjLink pid={pid} o={a.target} /></td>
                    <td className="nowrap">{PROGRESS[a.reported_progress] || "–"}</td>
                    <td style={{ minWidth: 260 }}>
                      {v ? (
                        <div className="stack-s">
                          <div className="row tight"><VerChip v={v.verdict} reason={v.reason} /><span className="small muted">{CONF[v.confidence_level]}</span></div>
                          <div className="small">{v.rationale}</div>
                          {full?.supporting?.length > 0 && <div className="small muted">{t("Ủng hộ:", "Supporting:")} {full.supporting.map((e) => e.label).join("; ")}</div>}
                          {full?.refuting?.length > 0 && <div className="small" style={{ color: "var(--refuted)" }}>{t("Bác bỏ:", "Refuting:")} {full.refuting.map((e) => e.label).join("; ")}</div>}
                          {v.missing_parts?.length > 0 && <div className="small muted">{t("Còn thiếu:", "Missing:")} {v.missing_parts.join(", ")}</div>}
                          {v.sources_missing?.length > 0 && <div className="small muted">{v.sources_missing.join("; ")}</div>}
                        </div>
                      ) : <span className="muted small">{t("Chưa kiểm chứng", "Not verified")}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

const PROG_OPTIONS = ["COMPLETED", "IN_PROGRESS", "NOT_STARTED"];

function NewReport({ pid, onDone }) {
  const { refresh } = useSession();
  const [period, setPeriod] = useState("");
  const [content, setContent] = useState("");
  const [draft, setDraft] = useState(null);
  const [items, setItems] = useState([]);
  const act = useAction();

  const parse = () =>
    act.run(async () => {
      const r = await api.post(`/projects/${pid}/reports/parse`, { content });
      setDraft(r.claims);
      setItems(r.items);
    }, t("Đã tách nhận định. Hãy xem lại phần gắn và mức tiến triển trước khi nộp.", "Claims extracted. Review the attached items and progress levels before submitting."));

  // không qua bước tách tự động: mỗi dòng của báo cáo là một nhận định để SV tự gắn và chọn mức
  const manual = () =>
    act.run(async () => {
      setItems(await api.get(`/projects/${pid}/plan-items`));
      const lines = content.split("\n").map((line) => line.replace(/^\s*[-*•]\s*/, "").trim()).filter(Boolean);
      setDraft(lines.map((text) => ({ text, atomic: [{ text, target_code: null, reported_progress: null, claim_type: "progress", manual: true }] })));
    }, t("Hãy gắn từng nhận định với mục kế hoạch và chọn mức tiến triển trước khi nộp.", "Attach each claim to a plan item and choose its progress level before submitting."));

  const upd = (ci, ai, k, v) =>
    setDraft((d) => d.map((c, i) => (i !== ci ? c : { ...c, atomic: c.atomic.map((a, j) => (j !== ai ? a : { ...a, [k]: v, ...(k === "target_code" ? { explicit_code: false, manual: true } : {}) })) })));
  const remove = (ci, ai) => setDraft((d) => d.map((c, i) => (i !== ci ? c : { ...c, atomic: c.atomic.filter((_, j) => j !== ai) })));
  const add = (ci) => setDraft((d) => d.map((c, i) => (i !== ci ? c : { ...c, atomic: [...c.atomic, { text: "", target_code: null, reported_progress: "COMPLETED", claim_type: "progress", manual: true }] })));

  const submit = () =>
    act.run(async () => {
      await api.post(`/projects/${pid}/reports`, { period, content, claims: draft });
      setDraft(null);
      setContent("");
      setPeriod("");
      onDone();
      refresh();
    }, t("Đã nộp báo cáo. Hệ thống đã kiểm chứng và cập nhật trạng thái.", "Report submitted. The system has verified it and updated the states."));

  return (
    <div className="panel stack-s">
      <ol className="steps">
        {[t("Nhập báo cáo", "Write report"), t("Tách nhận định", "Extract claims"), t("Kiểm tra và nộp", "Review and submit")].map((step, index) => (
          <li key={step} aria-current={index === (draft ? 2 : content.trim() ? 1 : 0) ? "step" : undefined}>{step}</li>
        ))}
      </ol>
      <h3>{t("Nộp báo cáo tiến độ", "Submit progress report")}</h3>
      <div className="row">
        <label className="field">{t("Kỳ báo cáo", "Report period")}<input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder={t("Kỳ 7 (ngày 71–84)", "Period 7 (days 71–84)")} /></label>
      </div>
      <label className="field">{t("Nội dung", "Content")}
        <textarea rows={4} value={content} disabled={act.busy} onChange={(e) => { setContent(e.target.value); setDraft(null); act.setDone(null); }}
                  placeholder={t("Ví dụ: Đã hoàn thành thiết kế API T5: đã viết tài liệu đặc tả endpoint /predict.", "E.g. Finished API design T5: wrote the specification for the /predict endpoint.")} />
      </label>
      <LlmNotice effect={t("Chưa tách tự động được nhận định; bạn có thể tự nhập nhận định và nộp như bình thường.", "Claims cannot be extracted automatically; you can enter them manually and submit as usual.")} />
      <div className="row tight">
        <button onClick={parse} disabled={!content.trim() || act.busy}>{t("Tách nhận định", "Extract claims")}</button>
        <button className="ghost" onClick={manual} disabled={!content.trim() || act.busy}>{t("Tự nhập nhận định", "Enter claims manually")}</button>
        {draft && <button className="primary" onClick={submit} disabled={!period.trim() || act.busy}>{t("Nộp báo cáo", "Submit report")}</button>}
      </div>
      <ActionNote a={act} />
      {draft && (
        <table className="plain">
          <thead><tr><th>{t("Nhận định nguyên tử", "Atomic claim")}</th><th>{t("Nói về", "About")}</th><th>{t("Mức", "Level")}</th><th /></tr></thead>
          <tbody>
            {draft.map((c, ci) => (
              <Fragment key={ci}>
                <tr><td colSpan={4} className="small muted">{t("Từ câu:", "From sentence:")} “{c.text}” <button className="ghost" onClick={() => add(ci)}>{t("Thêm nhận định", "Add claim")}</button></td></tr>
                {c.atomic.map((a, ai) => (
                  <tr key={`${ci}-${ai}`}>
                    <td><input style={{ width: "100%" }} value={a.text} onChange={(e) => upd(ci, ai, "text", e.target.value)} /></td>
                    <td>
                      <select value={a.target_code || ""} onChange={(e) => upd(ci, ai, "target_code", e.target.value || null)}>
                        <option value="">{t("(chưa gắn)", "(not attached)")}</option>
                        {items.map((it) => <option key={it.code} value={it.code}>{it.code} – {it.text.slice(0, 50)}</option>)}
                      </select>
                    </td>
                    <td>
                      <select value={a.reported_progress || ""} onChange={(e) => upd(ci, ai, "reported_progress", e.target.value || null)}>
                        <option value="">–</option>
                        {PROG_OPTIONS.map((p) => <option key={p} value={p}>{PROGRESS[p]}</option>)}
                      </select>
                    </td>
                    <td><button className="ghost" onClick={() => remove(ci, ai)}>{t("Bỏ", "Remove")}</button></td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
