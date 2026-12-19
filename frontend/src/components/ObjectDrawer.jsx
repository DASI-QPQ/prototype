import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ActionNote, ErrorBox, Lane, LinkItem, Loading, ObjLink, SevChip, VerChip, api, useAction, useLoad } from "./ui";
import { DISC, OBJ_TYPE, PAIR_LABEL, PERSPECTIVE, PROGRESS, REVIEW, date, dateTime } from "../lib/vocab";
import { useSession } from "../lib/session";
import { t } from "../lib/i18n";

export default function ObjectDrawer({ pid, type, id, historical, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);
  const { role, refresh } = useSession();
  const { data, error, loading, reload } = useLoad(() => api.get(`/projects/${pid}/objects/${type}/${id}`), [pid, type, id]);
  const act = useAction(() => {
    reload();
    refresh();
  });

  return (
    <dialog className="drawer" ref={dialog} onCancel={onClose} aria-label={t("Chi tiết đối tượng", "Object details")}>
      <div className="row" style={{ marginBottom: 16 }}>
        <span className="muted small">{OBJ_TYPE[type]}</span>
        <div className="spacer" />
        <button className="ghost" onClick={onClose} aria-label={t("Đóng", "Close")}>{t("Đóng", "Close")}</button>
      </div>
      {historical && <p className="notice">{t("Chi tiết hiển thị dữ liệu hiện tại.", "Details show current data.")}</p>}
      <ErrorBox error={error} retry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <div className="stack">
          <div>
            <h2>{data.object.code} {data.object.label}</h2>
            {data.object.due && (
              <div className="muted small" style={{ marginTop: 4 }}>
                {t("Dự kiến", "Planned")} {date(data.object.start)} – {date(data.object.due)}
                {data.object.date_notes?.length ? t(` (hạn suy theo ${data.object.date_notes.join(", ")})`, ` (due date inferred from ${data.object.date_notes.join(", ")})`) : ""}
              </div>
            )}
            {data.object.children?.length > 0 && (
              <div className="small" style={{ marginTop: 6 }}>
                {t("Gồm:", "Includes:")} {data.object.children.map((c, i) => <span key={i}>{i ? ", " : ""}<ObjLink pid={pid} o={c} /></span>)}
              </div>
            )}
          </div>

          {["ES", "RS", "OS"].map((p) => {
            const s = data.current[p];
            if (!s) return null;
            return (
              <section key={p} className={`persp ${p}`}>
                <div className="row">
                  <h3>{PERSPECTIVE[p].long}</h3>
                  <div className="spacer" />
                  <span className="muted small">{t("từ", "since")} {dateTime(s.valid_from)}</span>
                </div>
                <div style={{ maxWidth: 260, margin: "8px 0" }}><Lane p={p} s={{ ...s, reason: s.verification_reason }} /></div>
                <div className="small muted">
                  {t("Quy tắc", "Rule")} <b>{s.rule}</b> ({t("bộ quy tắc", "rule set")} {s.rule_version}){s.note ? ` – ${s.note}` : ""}
                </div>
                {p === "OS" && s.verification_reason && (
                  <div className="small" style={{ marginTop: 6 }}>
                    <VerChip v={s.verification} reason={s.verification_reason} />
                  </div>
                )}
                {s.input_claims?.length > 0 && (
                  <div style={{ marginTop: 8 }}>
                    <h4>{t("Nhận định được dùng", "Claims used")}</h4>
                    {s.input_claims.map((c) => (
                      <div key={c.id} className="small" style={{ marginTop: 4 }}>
                        “{c.text}” – {t("báo cáo mức", "reported as")} <b>{PROGRESS[c.reported_progress] || "–"}</b>{" "}
                        {c.verification && <VerChip v={c.verification.verdict} reason={c.verification.reason} short />}
                      </div>
                    ))}
                  </div>
                )}
                {s.input_verifications?.length > 0 && (
                  <div style={{ marginTop: 8 }}>
                    <h4>{t("Kết quả kiểm chứng được dùng", "Verification results used")}</h4>
                    {s.input_verifications.map((v) => (
                      <div key={v.id} className="small" style={{ marginTop: 4 }}>
                        <VerChip v={v.verdict} reason={v.reason} short /> “{v.claim.text}” – {v.rationale}
                      </div>
                    ))}
                  </div>
                )}
                {s.input_links?.length > 0 && (
                  <div style={{ marginTop: 8 }}>
                    <h4>{t("Bằng chứng được dùng", "Evidence used")}</h4>
                    {s.input_links.map((lk) => <LinkItem key={lk.id} pid={pid} lk={lk} showTarget={false} />)}
                  </div>
                )}
                {p === "OS" && (
                  <div className="row tight" style={{ marginTop: 10 }}>
                    <span className="small muted">{t("Xem xét:", "Review:")} <b>{REVIEW[s.review]}</b>{s.reviewed_by_name ? t(` bởi ${s.reviewed_by_name}`, ` by ${s.reviewed_by_name}`) : ""}{s.review_note ? ` – “${s.review_note}”` : ""}</span>
                    <div className="spacer" />
                    {role === "supervisor" && (
                      <>
                        <button className="ok" disabled={act.busy} onClick={() => act.run(() => api.post(`/states/${s.id}/review`, { review: "CONFIRMED" }), t("Đã xác nhận trạng thái theo bằng chứng.", "Evidence-based state confirmed."))}>{t("Xác nhận", "Confirm")}</button>
                        <button className="danger" disabled={act.busy} onClick={() => {
                          const note = prompt(t("Lý do bác bỏ trạng thái này?", "Reason for rejecting this state?"));
                          if (note !== null) act.run(() => api.post(`/states/${s.id}/review`, { review: "REJECTED", note }), t("Đã bác bỏ trạng thái.", "State rejected."));
                        }}>{t("Bác bỏ", "Reject")}</button>
                      </>
                    )}
                    <Link className="small" to={`/p/${pid}/trace/state/${s.id}`}>{t("Truy vết", "Trace")}</Link>
                  </div>
                )}
              </section>
            );
          })}
          <ActionNote a={act} />

          {data.signals.filter((f) => !f.resolved_at).length > 0 && (
            <section>
              <h3>{t("Phát hiện đang mở", "Open findings")}</h3>
              {data.signals.filter((f) => !f.resolved_at).map((f) => (
                <div key={f.id} className="row tight" style={{ marginTop: 6 }}>
                  <SevChip s={f.severity} />
                  <Link to={`/p/${pid}/findings/${f.id}`}>{f.risk_flag} – {f.title}</Link>
                </div>
              ))}
            </section>
          )}

          <section>
            <h3>{t("Sai lệch hiện tại", "Current discrepancies")}</h3>
            <table className="plain">
              <tbody>
                {["ES-RS", "ES-OS", "RS-OS"].map((pair) => {
                  const d = data.discrepancies.find((x) => x.pair === pair && !x.valid_to);
                  return (
                    <tr key={pair}>
                      <td>{PAIR_LABEL[pair]}</td>
                      <td><b>{d ? DISC[d.result] : "–"}</b></td>
                      <td className="muted small">{d ? t(`từ ${dateTime(d.valid_from)}`, `since ${dateTime(d.valid_from)}`) : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>

          <section>
            <h3>{t("Lịch sử trạng thái", "State history")}</h3>
            <p className="small muted">{t("State không bị sửa: mỗi thay đổi đóng bản cũ và mở bản mới.", "States are never edited: each change closes the old record and opens a new one.")}</p>
            <table className="plain">
              <thead><tr><th>{t("Góc nhìn", "Perspective")}</th><th>{t("Mức", "Level")}</th><th>{t("Quy tắc", "Rule")}</th><th>{t("Hiệu lực", "Valid")}</th></tr></thead>
              <tbody>
                {[...data.history].reverse().map((s) => (
                  <tr key={s.id}>
                    <td><span className={`chip ${s.perspective}`}>{PERSPECTIVE[s.perspective].short}</span></td>
                    <td>{PROGRESS[s.progress]} {s.verification && <VerChip v={s.verification} short />}</td>
                    <td className="small">{s.rule}</td>
                    <td className="small nowrap">{dateTime(s.valid_from)} – {s.valid_to ? dateTime(s.valid_to) : t("nay", "now")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {data.links.length > 0 && (
            <section>
              <h3>{t("Tất cả liên kết tới đối tượng", "All links to this object")}</h3>
              {data.links.map((lk) => <LinkItem key={lk.id} pid={pid} lk={lk} showTarget={false} />)}
            </section>
          )}
        </div>
      )}
    </dialog>
  );
}
