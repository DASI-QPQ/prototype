import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ActionNote, ErrorBox, Lane, LinkItem, Loading, PageHead, api, useAction, useLoad, useQueryField } from "../components/ui";
import { ARTIFACT_TYPE, LINK_TYPE, OBJ_TYPE, dateTime } from "../lib/vocab";
import { useAuthorName, useSession } from "../lib/session";
import { t } from "../lib/i18n";

export default function Artifacts() {
  const { pid } = useParams();
  const { tick } = useSession();
  const author = useAuthorName();
  const arts = useLoad(() => api.get(`/projects/${pid}/artifacts`), [pid, tick]);
  const [q, setQ] = useQueryField("q");
  const [type, setType] = useQueryField("type");
  const types = useMemo(() => [...new Set((arts.data || []).map((a) => a.type))], [arts.data]);
  const shown = (arts.data || []).filter((a) => (!type || a.type === type) && (!q || (a.title + a.uri).toLowerCase().includes(q.toLowerCase())));

  return (
    <div className="stack">
      <PageHead title={t("Sản phẩm", "Artifacts")} help={t("Mọi thứ hệ thống thu được từ kho mã, lần chạy kiểm thử và tài liệu nộp trực tiếp. Mỗi sản phẩm giữ đủ các phiên bản.", "Everything the system collects from code repositories, test runs and directly uploaded documents. Each artifact keeps all of its versions.")} />
      <Upload pid={pid} onDone={arts.reload} />
      <div className="row">
        <input placeholder={t("Tìm theo tên hoặc đường dẫn", "Search by name or path")} value={q} onChange={(e) => setQ(e.target.value)} className="artifact-search" aria-label={t("Tìm sản phẩm", "Find artifact")} />
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label={t("Loại sản phẩm", "Artifact type")}>
          <option value="">{t("Mọi loại", "All types")}</option>
          {types.map((ty) => <option key={ty} value={ty}>{ARTIFACT_TYPE[ty] || ty}</option>)}
        </select>
        <span className="muted small">{t(`${shown.length} sản phẩm`, `${shown.length} artifact${shown.length === 1 ? "" : "s"}`)}</span>
      </div>
      <ErrorBox error={arts.error} />
      {arts.loading && !arts.data && <Loading what={t("sản phẩm", "artifacts")} />}
      {arts.data && !shown.length && <div className="panel empty">{t("Không có sản phẩm phù hợp.", "No matching artifacts.")}</div>}
      <div className="panel flush">
        <table className="plain">
          <thead><tr><th>{t("Sản phẩm", "Artifact")}</th><th>{t("Loại", "Type")}</th><th>{t("Nguồn", "Source")}</th><th>{t("Phiên bản mới nhất", "Latest version")}</th><th>{t("Liên kết", "Links")}</th></tr></thead>
          <tbody>
            {shown.map((a) => (
              <tr key={a.id}>
                <td><Link to={`/p/${pid}/artifacts/${a.id}`}>{a.title}</Link><div className="muted small">{a.uri}</div></td>
                <td>{ARTIFACT_TYPE[a.type] || a.type}</td>
                <td>{a.source === "upload" ? t("Nộp trực tiếp", "Direct upload") : a.source === "github" ? t("Kho mã", "Code repository") : a.source}</td>
                <td className="small">{a.latest ? <>{a.latest.version.slice(0, 10)}, {dateTime(a.latest.occurred_at)}{a.latest.author ? `, ${author(a.latest.author)}` : ""}{a.latest.deleted ? t(" (đã xóa)", " (deleted)") : ""}</> : "–"}<div className="muted">{t(`${a.versions} phiên bản`, `${a.versions} version${a.versions === 1 ? "" : "s"}`)}</div></td>
                <td>{a.links || <span className="muted">0</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const UPLOAD_TYPES = ["meeting_minutes", "document", "dataset", "result_table", "experiment_log", "notebook", "slide", "source_file"];

function Upload({ pid, onDone }) {
  const { refresh, role } = useSession();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [target, setTarget] = useState("");
  const [ltype, setLtype] = useState("satisfies");
  const [rationale, setRationale] = useState("");
  const [utype, setUtype] = useState("");
  const [held, setHeld] = useState("");
  const plan = useLoad(() => (open ? api.get(`/projects/${pid}/plan`) : Promise.resolve(null)), [pid, open]);
  const act = useAction(() => {
    onDone();
    refresh();
  });
  const readFile = (f) => {
    if (!f) return;
    setTitle(f.name);
    if (!utype && /bien_ban|minutes|meeting|hop/i.test(f.name)) setUtype("meeting_minutes");
    f.text().then(setContent);
  };
  const submit = () =>
    act.run(() => api.post(`/projects/${pid}/uploads`, {
      title, content, type: utype || null,
      occurred_at: held ? new Date(Math.min(Date.now(), new Date(`${held}T12:00:00`).getTime())).toISOString() : null,
      targets: target ? [{ code: target, link_type: ltype, rationale }] : [],
    }), target && ltype !== "relates_to" && role !== "supervisor"
      ? t("Đã lưu phiên bản mới. Liên kết bạn khai đang chờ giảng viên hướng dẫn xác nhận.", "Saved a new version. The link you declared awaits the supervisor's confirmation.")
      : t("Đã lưu phiên bản mới và cập nhật trạng thái.", "Saved a new version and updated the states."));

  if (!open) return <div><button onClick={() => setOpen(true)}>{t("Nộp tài liệu trực tiếp", "Upload a document directly")}</button></div>;
  return (
    <div className="panel stack-s">
      <div className="row"><h3>{t("Nộp tài liệu trực tiếp", "Upload a document directly")}</h3><div className="spacer" /><button className="ghost" onClick={() => setOpen(false)}>{t("Đóng", "Close")}</button></div>
      <p className="small muted">{t("Tài liệu nộp trực tiếp có nguồn gốc yếu hơn kho mã: hệ thống chỉ biết ai nộp và lúc nào. Nội dung trùng phiên bản đã lưu sẽ không tạo phiên bản mới.", "Directly uploaded documents have weaker provenance than a code repository: the system only knows who uploaded them and when. Content identical to a stored version does not create a new version.")}</p>
      <div className="row">
        <input type="file" accept=".md,.txt,.csv,.json,.py,.log" onChange={(e) => readFile(e.target.files[0])} />
        <label className="field" style={{ flex: 1 }}>{t("Tên tệp", "File name")}<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="bien_ban_hop_tuan_7.md" /></label>
      </div>
      <div className="row">
        <label className="field">{t("Loại tài liệu", "Document type")}
          <select value={utype} onChange={(e) => setUtype(e.target.value)}>
            <option value="">{t("Đoán theo tên tệp", "Guess from file name")}</option>
            {UPLOAD_TYPES.map((ty) => <option key={ty} value={ty}>{ARTIFACT_TYPE[ty] || ty}</option>)}
          </select>
        </label>
        <label className="field">{utype === "meeting_minutes" ? t("Ngày họp", "Meeting date") : t("Ngày tạo (không bắt buộc)", "Creation date (optional)")}
          <input type="date" value={held} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setHeld(e.target.value)} />
        </label>
        {utype === "meeting_minutes" && (
          <p className="small muted" style={{ flex: 1 }}>{t("Đoạn nào trong biên bản nhắc tới mã hoặc bí danh của một mục kế hoạch sẽ được đề xuất liên kết tới mục đó. Trạng thái được tính theo ngày họp, không theo ngày nộp.", "Any passage of the minutes that mentions the code or alias of a plan item will be proposed as a link to that item. States are computed by meeting date, not upload date.")}</p>
        )}
      </div>
      <label className="field">{t("Nội dung", "Content")}<textarea rows={6} className="code" value={content} onChange={(e) => setContent(e.target.value)} /></label>
      <div className="row">
        <label className="field">{t("Khai báo liên kết tới (không bắt buộc)", "Declare a link to (optional)")}
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">{t("Không khai báo – để hệ thống đề xuất", "Don't declare – let the system propose")}</option>
            {plan.data?.items.map((it) => <option key={it.code} value={it.code}>{it.code} – {it.text.slice(0, 60)}</option>)}
          </select>
        </label>
        {target && (
          <>
            <label className="field">{t("Quan hệ", "Relation")}
              <select value={ltype} onChange={(e) => setLtype(e.target.value)}>
                {["satisfies", "violates", "relates_to"].map((lt) => <option key={lt} value={lt}>{LINK_TYPE[lt]}</option>)}
              </select>
            </label>
            <label className="field" style={{ flex: 1 }}>{t("Căn cứ", "Rationale")}<input value={rationale} onChange={(e) => setRationale(e.target.value)} /></label>
          </>
        )}
      </div>
      <div><button className="primary" disabled={!title || !content || act.busy || (utype === "meeting_minutes" && !held)} onClick={submit}>{t("Lưu tài liệu", "Save document")}</button></div>
      <ActionNote a={act} />
    </div>
  );
}

export function ArtifactDetail() {
  const { pid, aid } = useParams();
  const { tick, role, refresh } = useSession();
  const author = useAuthorName();
  const art = useLoad(() => api.get(`/artifacts/${aid}`), [aid, tick]);
  const impact = useLoad(() => api.get(`/projects/${pid}/impact/artifact/${aid}`), [pid, aid, tick]);
  const [vid, setVid] = useState(null);
  useEffect(() => {
    if (art.data && !vid) setVid(art.data.versions[0]?.id);
  }, [art.data]); // eslint-disable-line
  const ver = useLoad(() => (vid ? api.get(`/artifact-versions/${vid}`) : Promise.resolve(null)), [vid]);
  const plan = useLoad(() => api.get(`/projects/${pid}/plan`), [pid]);
  const [form, setForm] = useState({ target_code: "", link_type: "satisfies", rationale: "", excerpt_query: "" });
  const act = useAction(() => {
    art.reload();
    impact.reload();
    refresh();
  });

  if (art.error) return <ErrorBox error={art.error} />;
  if (!art.data) return <Loading what={t("sản phẩm", "artifact")} />;
  const a = art.data;
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="muted small"><Link to={`/p/${pid}/artifacts`}>{t("Sản phẩm", "Artifacts")}</Link> / {ARTIFACT_TYPE[a.type] || a.type}</div>
          <h2>{a.title}</h2>
          <div className="sub">{a.uri}</div>
        </div>
      </div>
      <div className="split">
        <div className="stack">
          <div className="panel flush">
            <div style={{ padding: "12px 16px 4px" }}><h3>{t("Phiên bản", "Versions")}</h3></div>
            <ul className="list">
              {a.versions.map((v) => (
                <li key={v.id} className={vid === v.id ? "sel" : ""} onClick={() => setVid(v.id)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setVid(v.id)}>
                  <div className="row tight"><b>{v.version.slice(0, 12)}</b>{v.deleted && <span className="chip REJECTED">{t("đã xóa", "deleted")}</span>}{v.meta?.weak_provenance && <span className="chip">{t("nguồn gốc yếu", "weak provenance")}</span>}</div>
                  <div className="small muted">
                    {t("Xảy ra", "Occurred")} {dateTime(v.occurred_at)}{v.recorded_at !== v.occurred_at ? t(`, ghi nhận ${dateTime(v.recorded_at)}`, `, recorded ${dateTime(v.recorded_at)}`) : ""}
                    {v.author_login ? `, ${author(v.author_login)}` : ""}{v.meta?.author_unmapped ? t(" (chưa ánh xạ người dùng)", " (not mapped to a user)") : ""}
                  </div>
                  {v.meta?.message && <div className="small">{v.meta.message.split("\n")[0]}</div>}
                </li>
              ))}
            </ul>
          </div>
          <div className="panel">
            <h3>{t("Ảnh hưởng", "Impact")}</h3>
            <p className="small muted">{t("Các phần kế hoạch đang dùng sản phẩm này làm căn cứ, kể cả cấp trên.", "Plan items that use this artifact as evidence, including their parents.")}</p>
            {impact.data?.objects.length === 0 && <p className="small muted">{t("Chưa phần nào dùng sản phẩm này.", "No plan item uses this artifact yet.")}</p>}
            {impact.data?.objects.map((o) => (
              <div key={`${o.type}${o.id}`} className="ev">
                <div className="ev-head"><Link to={`/p/${pid}?obj=${o.type}:${o.id}`}><b>{o.code}</b></Link><span className="muted small">{OBJ_TYPE[o.type]}</span></div>
                {o.states.OS && <div style={{ maxWidth: 220, marginTop: 4 }}><Lane p="OS" s={o.states.OS} /></div>}
                {o.signals.map((f) => <div key={f.id} className="small"><Link to={`/p/${pid}/findings/${f.id}`}>{f.risk_flag}: {f.title}</Link></div>)}
              </div>
            ))}
          </div>
        </div>
        <div className="stack">
          {ver.data && (
            <div className="panel">
              <div className="row"><h3>{t("Nội dung phiên bản", "Content of version")} {ver.data.version.slice(0, 12)}</h3><div className="spacer" /><Link className="small" to={`/p/${pid}/trace/artifact_version/${ver.data.id}`}>{t("Truy vết nguồn gốc", "Trace provenance")}</Link></div>
              {ver.data.description && <div className="notice small" style={{ margin: "8px 0", whiteSpace: "pre-wrap" }}>{ver.data.description}</div>}
              <pre className="excerpt" style={{ maxHeight: 420, borderLeftColor: "var(--rule)" }}>{ver.data.content || t("(không có nội dung văn bản)", "(no text content)")}</pre>
              <p className="small muted" style={{ marginTop: 8 }}>{t(`${ver.data.evidence.length} đoạn bằng chứng đã được trích từ phiên bản này. Mã băm nội dung ${ver.data.content_hash.slice(0, 16)}.`,
                `${ver.data.evidence.length} evidence excerpt${ver.data.evidence.length === 1 ? " was" : "s were"} extracted from this version. Content hash ${ver.data.content_hash.slice(0, 16)}.`)}</p>
              <hr />
              <h4>{t("Khai báo liên kết từ phiên bản này", "Declare a link from this version")}</h4>
              <div className="row" style={{ marginTop: 8 }}>
                <select value={form.target_code} onChange={(e) => setForm({ ...form, target_code: e.target.value })} aria-label={t("Đích", "Target")}>
                  <option value="">{t("Chọn phần kế hoạch…", "Choose a plan item…")}</option>
                  {plan.data?.items.map((it) => <option key={it.code} value={it.code}>{it.code} – {it.text.slice(0, 50)}</option>)}
                </select>
                <select value={form.link_type} onChange={(e) => setForm({ ...form, link_type: e.target.value })} aria-label={t("Quan hệ", "Relation")}>
                  {["satisfies", "violates", "relates_to"].map((lt) => <option key={lt} value={lt}>{LINK_TYPE[lt]}</option>)}
                </select>
                <input style={{ flex: 1 }} placeholder={t("Căn cứ (bắt buộc)", "Rationale (required)")} value={form.rationale} onChange={(e) => setForm({ ...form, rationale: e.target.value })} />
              </div>
              <div className="row" style={{ marginTop: 8 }}>
                <input style={{ flex: 1 }} placeholder={t("Từ khóa để chọn đoạn trích (không bắt buộc)", "Keywords to pick the excerpt (optional)")} value={form.excerpt_query} onChange={(e) => setForm({ ...form, excerpt_query: e.target.value })} />
                <button className="primary" disabled={!form.target_code || !form.rationale || act.busy || !role}
                        onClick={() => act.run(() => api.post(`/projects/${pid}/links`, { version_id: ver.data.id, ...form }), role === "supervisor" || form.link_type === "relates_to" ? t("Đã khai báo liên kết.", "Link declared.") : t("Đã gửi liên kết, chờ giảng viên hướng dẫn xác nhận.", "Link sent, awaiting the supervisor's confirmation."))}>{role === "supervisor" || form.link_type === "relates_to" ? t("Khai báo liên kết", "Declare link") : t("Đề nghị GVHD xác nhận", "Ask supervisor to confirm")}</button>
              </div>
              <ActionNote a={act} />
            </div>
          )}
          <div className="panel">
            <h3>{t("Liên kết từ sản phẩm này", "Links from this artifact")}</h3>
            {a.links.length === 0 && <p className="small muted">{t("Chưa có liên kết nào.", "No links yet.")}</p>}
            {a.links.map((lk) => <LinkItem key={lk.id} pid={pid} lk={lk} />)}
          </div>
        </div>
      </div>
    </div>
  );
}
