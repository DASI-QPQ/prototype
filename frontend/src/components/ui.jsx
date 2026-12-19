import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { t } from "../lib/i18n";
import { useAuthorName } from "../lib/session";
import {
  ARTIFACT_TYPE, CONF, DISC, LINK_STATUS, LINK_TYPE, METHOD, OBJ_TYPE, PAIRS, PAIR_LABEL, PERSPECTIVE, PROGRESS, REASON, SEVERITY,
  VERIFICATION, dateTime,
} from "../lib/vocab";

export function useQueryField(name, fallback = "") {
  const [params, setParams] = useSearchParams();
  const update = (value) => {
    const next = new URLSearchParams(params);
    if (value === fallback) next.delete(name);
    else next.set(name, value);
    setParams(next, { replace: true });
  };
  return [params.get(name) || fallback, update];
}

export function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const request = useRef(0);
  const load = useCallback(() => {
    const id = ++request.current;
    setState((s) => ({ ...s, loading: true }));
    return fn()
      .then((data) => id === request.current && setState({ data, error: null, loading: false }))
      .catch((error) => id === request.current && setState({ data: null, error, loading: false }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    load();
    return () => { request.current++; };
  }, [load]);
  return { ...state, reload: load };
}

export function Loading({ what }) {
  return <div className="empty loading" role="status">{t("Đang tải", "Loading")} {what ?? t("dữ liệu", "data")}…</div>;
}

export function ErrorBox({ error, retry }) {
  if (!error) return null;
  return <div className="notice error" role="alert">{error.message || String(error)}
    {retry && <button onClick={retry}>{t("Thử lại", "Retry")}</button>}
  </div>;
}

/* Dịch vụ LLM chưa sẵn sàng: nói rõ phần nào bị ảnh hưởng và người dùng làm tiếp được gì */
export function LlmNotice({ effect }) {
  const sys = useLoad(() => api.get("/system"), []);
  const st = sys.data?.llm_status;
  if (!st || st.ready) return null;
  return <div className="notice small">{t(st.error, "The LLM service is not available.")} {effect}</div>;
}

export function Lane({ p, s, compact }) {
  if (!s) return <span className="lane-empty">–</span>;
  return (
    <div className={`lane ${p} ${s.verification || ""}`} title={s.rule ? `${t("Quy tắc", "Rule")} ${s.rule}` : undefined}>
      <div className={`lane-bar ${s.progress}`}><i /></div>
      {!compact && (
        <div className="lane-text">
          <b>{PROGRESS[s.progress]}</b>
          {p === "OS" && s.verification && <VerChip v={s.verification} reason={s.reason} short />}
        </div>
      )}
    </div>
  );
}

export function VerChip({ v, reason, short }) {
  if (!v) return null;
  return (
    <span className={`chip ${v}`} title={reason ? REASON[reason] : undefined}>
      {VERIFICATION[v]}
      {!short && reason ? ` – ${REASON[reason]}` : ""}
    </span>
  );
}

export function SevChip({ s }) {
  return <span className={`chip ${s}`}>{SEVERITY[s]}</span>;
}

/**
 * Cột sai lệch: chỉ ghi các cặp lệch nhau (“Báo cáo < Kế hoạch”: góc nhìn sau chậm hơn góc nhìn trước).
 * Không cặp nào lệch: “Khớp” khi cả ba cặp khớp, “?” khi còn cặp chưa so được. aria-label luôn đủ ba cặp.
 */
export function DiscCell({ r }) {
  const pairs = PAIRS.map((k) => [k, r[k]]);
  const full = pairs.map(([k, v]) => `${PAIR_LABEL[k]}: ${v ? DISC[v] : "–"}`).join("; ");
  const off = pairs.filter(([, v]) => v === "BEHIND" || v === "AHEAD");
  const label = (k, v) => {
    const [a, b] = k.split("-");
    return `${PERSPECTIVE[b].short} ${v === "BEHIND" ? "<" : ">"} ${PERSPECTIVE[a].short}`;
  };
  return (
    <div className="discs" title={full} aria-label={full}>
      {off.length > 0
        ? off.map(([k, v]) => <span key={k} className={`disc ${v}`}>{label(k, v)}</span>)
        : pairs.every(([, v]) => v === "CONSISTENT")
          ? <span className="disc CONSISTENT">{DISC.CONSISTENT}</span>
          : pairs.some(([, v]) => v) ? <span className="disc UNDETERMINED">?</span> : <span className="disc">–</span>}
    </div>
  );
}

export function ObjLink({ pid, o }) {
  if (!o) return <span className="muted">–</span>;
  const plan = ["task", "milestone", "criterion", "goal", "project"].includes(o.type);
  const to = plan ? `/p/${pid}?obj=${o.type}:${o.id}` : `/p/${pid}/trace/${o.type}/${o.id}`;
  return (
    <Link to={to} title={OBJ_TYPE[o.type]}>
      <b>{o.code}</b> <span className="muted">{o.label?.length > 70 ? o.label.slice(0, 70) + "…" : o.label}</span>
    </Link>
  );
}

/** Một Trace Link có bằng chứng: loại, trạng thái, đoạn trích, phiên bản, căn cứ. */
export function LinkItem({ pid, lk, actions, showTarget = true }) {
  const author = useAuthorName();
  const ev = lk.evidence;
  const neg = ["refutes", "violates"].includes(lk.link_type);
  const cls = lk.status === "PROPOSED" || lk.needs_recheck ? "pending" : neg ? "refute" : "";
  return (
    <div className="ev">
      <div className="ev-head">
        <span className={`chip ${lk.status}`}>{LINK_STATUS[lk.status]}</span>
        {lk.needs_recheck && <span className="chip recheck">{t("Cần kiểm tra lại", "Needs recheck")}</span>}
        <span>
          {ev ? <Link to={`/p/${pid}/artifacts/${ev.artifact.id}`}>{ev.artifact.title}</Link> : <ObjLink pid={pid} o={lk.source} />}{" "}
          <b>{LINK_TYPE[lk.link_type]}</b>{showTarget && <> <ObjLink pid={pid} o={lk.target} /></>}
        </span>
      </div>
      <div className="ev-meta">
        {METHOD[lk.method]}
        {lk.rule_code ? ` ${lk.rule_code}` : ""} · {CONF[lk.confidence_level]} ({lk.confidence})
        {ev && <> · {ARTIFACT_TYPE[ev.artifact.type] || ev.artifact.type}, {t("phiên bản", "version")} {ev.version.version.slice(0, 10)} ({dateTime(ev.version.occurred_at)}{ev.version.author ? `, ${author(ev.version.author)}` : ""})</>}
        {lk.confirmed_by_name && <> · {t("xác nhận bởi", "confirmed by")} {lk.confirmed_by_name}</>}
      </div>
      {lk.rationale && <div className="small" style={{ marginTop: 4 }}>{lk.rationale}</div>}
      {ev && <pre className={`excerpt ${cls} ${ev.granularity === "paragraph" ? "prose" : ""}`}>{ev.excerpt}</pre>}
      {ev && (
        <div className="ev-meta">
          {t("Vị trí", "Location")}: {ev.granularity}
          {ev.locator?.symbol ? ` ${ev.locator.symbol}, ${t("dòng", "lines")} ${ev.locator.line_start}–${ev.locator.line_end}` : ""}
          {ev.locator?.section ? ` – ${t("mục", "section")} “${ev.locator.section}”, ${t("đoạn", "paragraph")} ${ev.locator.paragraph}` : ""}
          {ev.locator?.rows !== undefined ? ` – ${ev.locator.rows} ${t("dòng", "rows")}` : ""}
          {" · "}
          <Link to={`/p/${pid}/trace/trace_link/${lk.id}`}>{t("Truy vết", "Trace")}</Link>
        </div>
      )}
      {actions}
    </div>
  );
}

/** Danh sách bằng chứng trong gói đề xuất (dạng rút gọn từ package). */
export function PkgEvidence({ pid, items, kind }) {
  const author = useAuthorName();
  if (!items?.length) return null;
  return items.map((e) => (
    <div className="ev" key={`${e.link_id}`}>
      <div className="ev-head">
        <span className={`chip ${e.status}`}>{LINK_STATUS[e.status]}</span>
        {e.needs_recheck && <span className="chip recheck">{t("Cần kiểm tra lại", "Needs recheck")}</span>}
        <span>
          <Link to={`/p/${pid}/artifacts/${e.artifact.id}`}>{e.artifact.title}</Link> <b>{LINK_TYPE[e.link_type]}</b> {e.target}
        </span>
      </div>
      <div className="ev-meta">
        {METHOD[e.method]}{e.rule_code ? ` ${e.rule_code}` : ""} · {t("phiên bản", "version")} {e.version.slice(0, 10)} ({dateTime(e.occurred_at)}
        {e.author ? `, ${author(e.author)}` : ""}) · <Link to={`/p/${pid}/trace/trace_link/${e.link_id}`}>{t("Truy vết", "Trace")}</Link>
      </div>
      {e.rationale && <div className="small">{e.rationale}</div>}
      <pre className={`excerpt ${kind === "refute" ? "refute" : kind === "pending" ? "pending" : ""} ${e.granularity === "paragraph" ? "prose" : ""}`}>{e.excerpt}</pre>
    </div>
  ));
}

export function useAction(after) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(null);
  const running = useRef(false);
  const run = async (fn, msg) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const r = await fn();
      setDone((typeof msg === "function" ? msg(r) : msg) || t("Đã lưu.", "Saved."));
      after && (await after(r));
      return r;
    } catch (e) {
      setError(e);
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  return { busy, error, done, run, setDone };
}

export function ActionNote({ a }) {
  return (
    <>
      {a.error && <div className="notice error" style={{ marginTop: 8 }}>{a.error.message}</div>}
      {a.done && <div className="notice ok" style={{ marginTop: 8 }}>{a.done}</div>}
    </>
  );
}

export { api };

/**
 * Mở đầu một mục trong đề tài. Tên mục đã nằm trên tab nên tiêu đề chỉ dành cho trình đọc màn hình;
 * đoạn giải thích gập vào "Cách đọc trang này" để bảng/danh sách chính lên gần đầu màn hình.
 */
/** Đóng một <details> dùng làm menu/popover khi bấm ra ngoài hoặc nhấn Esc (Esc trả focus về summary). */
export function useDismiss(ref) {
  useEffect(() => {
    const close = (e) => {
      const d = ref.current;
      if (!d?.open) return;
      if (e.type === "keydown" ? e.key === "Escape" : !d.contains(e.target)) {
        d.open = false;
        if (e.type === "keydown") d.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [ref]);
}

export function PageHead({ title, help, children }) {
  const ref = useRef(null);
  useDismiss(ref);
  return (
    <div className="page-head compact">
      <h2 className="page-title">{title}</h2>
      {help && (
        <details className="howto" ref={ref}>
          <summary>{t("Cách đọc trang này", "How to read this page")}</summary>
          <div className="howto-body">{help}</div>
        </details>
      )}
      <div className="spacer" />
      {children}
    </div>
  );
}
