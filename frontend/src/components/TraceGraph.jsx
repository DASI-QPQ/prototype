import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { t } from "../lib/i18n";
import { OBJ_TYPE, REL, humanize } from "../lib/vocab";

// Màu theo token CSS (đổi theo chế độ sáng/tối): đỏ = phát hiện/quyết định, xanh = kế hoạch, hổ phách = báo cáo, xanh lá = bằng chứng.
const COLORS = {
  signal_record: "var(--refuted)", rule: "var(--ink)", state: "var(--es)", discrepancy: "var(--conflict)", verification_result: "var(--os-fill)",
  trace_link: "var(--ink-3)", evidence: "var(--os-fill)", artifact_version: "var(--os-fill)", artifact: "var(--os-fill)", atomic_claim: "var(--rs)",
  report: "var(--rs)", activity: "var(--ink-2)", agent: "var(--ink)", task: "var(--es)", criterion: "var(--es)", milestone: "var(--es)",
  decision: "var(--refuted)",
};

const W = 196, H = 44, GX = 64, GY = 12;

/** Đồ thị truy vết xếp theo tầng: cột = khoảng cách từ phát hiện (chiều dẫn xuất). */
export default function TraceGraph({ pid, graph }) {
  const nav = useNavigate();
  const [zoom, setZoom] = useState(100);
  const [list, setList] = useState(() => window.matchMedia("(max-width: 600px)").matches);
  const [active, setActive] = useState(null);
  const layout = useMemo(() => {
    const cols = {};
    graph.nodes.forEach((n) => (cols[n.depth] ||= []).push(n));
    const pos = {};
    let maxRows = 0;
    Object.entries(cols).forEach(([d, ns]) => {
      ns.sort((a, b) => a.type.localeCompare(b.type) || String(a.id).localeCompare(String(b.id)));
      ns.forEach((n, i) => (pos[n.key] = { x: 16 + Number(d) * (W + GX), y: 16 + i * (H + GY) }));
      maxRows = Math.max(maxRows, ns.length);
    });
    const depth = Math.max(0, ...graph.nodes.map((n) => n.depth));
    return { pos, w: 32 + (depth + 1) * (W + GX) - GX, h: 48 + maxRows * (H + GY) - GY };
  }, [graph]);

  const name = (n) => `${OBJ_TYPE[n.type] || n.type} · ${n.code}`;
  const byKey = Object.fromEntries(graph.nodes.map((n) => [n.key, n]));
  const relation = (e) => REL[e.relation] || e.relation;
  const seen = new Set();
  const edges = graph.edges.filter((e) => {
    const k = e.from + ">" + e.to;
    if (seen.has(k) || !layout.pos[e.from] || !layout.pos[e.to]) return false;
    seen.add(k);
    return true;
  });

  return (
    <div className="stack-s">
      <div className="row tight">
        <button onClick={() => setList(!list)}>{list ? t("Đồ thị", "Graph") : t("Danh sách", "List")}</button>
        {!list && <>
          <button disabled={zoom <= 50} aria-label={t("Thu nhỏ", "Zoom out")} onClick={() => setZoom(zoom - 25)}>−</button>
          <button aria-label={t("Đặt lại tỷ lệ", "Reset zoom")} onClick={() => setZoom(100)}>{zoom}%</button>
          <button disabled={zoom >= 200} aria-label={t("Phóng to", "Zoom in")} onClick={() => setZoom(zoom + 25)}>+</button>
        </>}
      </div>
      {list ? <ul className="trace-list">
        {graph.nodes.map((n) => (
          <li key={n.key} style={{ borderLeftColor: COLORS[n.type] }}>
            <b>{name(n)}</b>
            {n.type === "rule" ? humanize(n.label) :
              <button className="ghost" onClick={() => nav("/p/" + pid + "/trace/" + n.type + "/" + n.id)}>{humanize(n.label) || n.code}</button>}
            <small className="muted">{edges.filter((e) => e.from === n.key).map((e) => relation(e) + ": " + name(byKey[e.to])).join("; ")}</small>
          </li>
        ))}
      </ul> : <div className="trace-wrap" style={{ maxHeight: 560 }}>
      <svg width={layout.w * zoom / 100} height={layout.h * zoom / 100} viewBox={[0, 0, layout.w, layout.h].join(" ")} role="group" aria-label={t("Đồ thị truy vết", "Trace graph")}>
        {edges.map((e, i) => {
          const a = layout.pos[e.from], b = layout.pos[e.to];
          const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2;
          const back = x2 <= x1;
          const d = back
            ? `M${x1 - W / 2},${a.y + H} C${x1 - W / 2},${a.y + H + 30} ${x2 + W / 2},${b.y + H + 30} ${x2 + W / 2},${b.y + H}`
            : `M${x1},${y1} C${x1 + GX / 2},${y1} ${x2 - GX / 2},${y2} ${x2},${y2}`;
          return (
            <g key={i}>
              <path className={active === e.from || active === e.to ? "trace-edge highlighted" : "trace-edge"} d={d}><title>{relation(e)}</title></path>
            </g>
          );
        })}
        {graph.nodes.map((n) => {
          const p = layout.pos[n.key];
          const clickable = n.type !== "rule";
          const full = humanize(n.label);
          const label = full.length > 28 ? full.slice(0, 27) + "…" : full;
          return (
            <g key={n.key} className="trace-node" transform={`translate(${p.x},${p.y})`}
               role={clickable ? "link" : undefined} aria-label={n.code + " " + full}
               onMouseEnter={() => setActive(n.key)} onMouseLeave={() => setActive(null)}
               onFocus={() => setActive(n.key)} onBlur={() => setActive(null)}
               style={{ cursor: clickable ? "pointer" : "default" }} tabIndex={clickable ? 0 : -1}
               onClick={() => clickable && nav(`/p/${pid}/trace/${n.type}/${n.id}`)}
               onKeyDown={(ev) => ev.key === "Enter" && clickable && nav(`/p/${pid}/trace/${n.type}/${n.id}`)}>
              <rect width={W} height={H} rx="7" />
              <rect width="4" height={H} rx="2" style={{ fill: COLORS[n.type] || "var(--ink-3)", stroke: "none" }} />
              <text x="12" y="16" className="t">{name(n)}</text>
              <text x="12" y="33">{label}</text>
              <title>{`${OBJ_TYPE[n.type] || n.type} ${n.code}: ${full}`}</title>
            </g>
          );
        })}
      </svg>
      </div>}
    </div>
  );
}
