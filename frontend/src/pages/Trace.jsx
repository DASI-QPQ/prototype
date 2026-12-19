import { Fragment } from "react";
import { Link, useParams } from "react-router-dom";
import { ErrorBox, LinkItem, Loading, api, useLoad } from "../components/ui";
import { OBJ_TYPE, REL, humanize } from "../lib/vocab";
import { t } from "../lib/i18n";

function NodeRef({ pid, n }) {
  if (n.type === "rule") return <span><b>{n.code}</b> <span className="muted">{n.label}</span></span>;
  return (
    <Link to={`/p/${pid}/trace/${n.type}/${n.id}`}>
      <span className="muted small">{OBJ_TYPE[n.type] || n.type}</span> <b>{n.code}</b> <span className="muted">{humanize(n.label).slice(0, 90)}</span>
    </Link>
  );
}

export default function Trace() {
  const { pid, otype, oid } = useParams();
  const { data, error, loading } = useLoad(() => api.get(`/trace/${otype}/${oid}`), [otype, oid]);
  if (error) return <ErrorBox error={error} />;
  if (loading && !data) return <Loading what={t("đồ thị nguồn gốc", "provenance graph")} />;
  const plan = ["task", "milestone", "criterion", "goal", "project"].includes(otype);
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="muted small">{t("Truy vết nguồn gốc", "Provenance trace")}</div>
          <h2>{OBJ_TYPE[otype] || otype} {data.node.code}</h2>
          <div className="sub">{humanize(data.node.label)}</div>
        </div>
        <div className="spacer" />
        {plan && <Link className="btn" to={`/p/${pid}?obj=${otype}:${oid}`}>{t("Mở trong tổng quan", "Open in overview")}</Link>}
        {otype === "signal_record" && <Link className="btn" to={`/p/${pid}/findings/${oid}`}>{t("Mở phát hiện", "Open finding")}</Link>}
      </div>
      {otype === "trace_link" && data.detail && <div className="panel"><LinkItem pid={pid} lk={data.detail} /></div>}
      {otype !== "trace_link" && data.detail && (
        <div className="panel">
          <h3>{t("Thuộc tính", "Attributes")}</h3>
          <dl className="kv" style={{ marginTop: 8 }}>
            {Object.entries(data.detail).filter(([k, v]) => v !== null && v !== "" && typeof v !== "object").map(([k, v]) => (
              <Fragment key={k}><dt>{k}</dt><dd style={{ wordBreak: "break-word" }}>{String(v)}</dd></Fragment>
            ))}
            {Object.entries(data.detail).filter(([, v]) => v && typeof v === "object").map(([k, v]) => (
              <Fragment key={k}><dt>{k}</dt><dd><code>{JSON.stringify(v).slice(0, 400)}</code></dd></Fragment>
            ))}
          </dl>
          {data.detail.excerpt && <pre className="excerpt">{data.detail.excerpt}</pre>}
        </div>
      )}
      <div className="grid-2">
        <div className="panel">
          <h3>{t("Dẫn xuất từ (đi ngược về nguồn)", "Derived from (back to the sources)")}</h3>
          {data.out.length === 0 && <p className="muted small">{t("Không có quan hệ.", "No relations.")}</p>}
          {data.out.map((e, i) => (
            <div key={i} className="ev"><div className="small muted">{REL[e.relation] || e.relation}</div><NodeRef pid={pid} n={e.node} /></div>
          ))}
        </div>
        <div className="panel">
          <h3>{t("Được dùng bởi", "Used by")}</h3>
          {data.in.length === 0 && <p className="muted small">{t("Chưa đối tượng nào dùng.", "Not used by anything yet.")}</p>}
          {data.in.map((e, i) => (
            <div key={i} className="ev">
              <div className="small muted">{REL[e.relation] || e.relation.replace("target_of:", t("là đích của liên kết ", "is the target of link "))} {e.bundle && <span className="chip" style={{ marginLeft: 4 }}>{e.bundle}</span>}</div>
              <NodeRef pid={pid} n={e.node} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
