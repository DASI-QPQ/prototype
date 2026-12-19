import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import Brand from "./Brand";
import { useDismiss } from "./ui";
import { getLang, setLang, t } from "../lib/i18n";
import { ROLE } from "../lib/vocab";
import { useTheme } from "../lib/theme";
import { FolderIcon, Icon, MoonIcon, SunIcon } from "./icons";

/** Chữ cái đầu của tên gọi (từ cuối trong họ tên tiếng Việt). */
const initial = (name) => (name || "?").trim().split(/\s+/).pop().charAt(0).toUpperCase();

export function ThemeSwitch({ className = "rail-item" }) {
  const [theme, setTheme] = useTheme();
  const dark = theme === "dark";
  return (
    <button type="button" className={`${className} theme-switch`} role="switch" aria-checked={dark}
            aria-label={t("Chế độ tối", "Dark mode")}
            data-tip={dark ? t("Chế độ tối: bật", "Dark mode: on") : t("Chế độ tối: tắt", "Dark mode: off")}
            onClick={() => setTheme(dark ? "light" : "dark")}>
      {dark ? <MoonIcon /> : <SunIcon />}
    </button>
  );
}

/** Đổi ngôn ngữ giao diện Việt ↔ Anh. Nút hiện ngôn ngữ sẽ chuyển sang. */
export function LangSwitch({ className = "rail-item" }) {
  const en = getLang() === "en";
  return (
    <button type="button" className={`${className} lang-switch`} lang={en ? "vi" : "en"}
            aria-label={en ? "Chuyển sang tiếng Việt" : "Switch to English"}
            data-tip={en ? "Tiếng Việt" : "English"}
            onClick={() => setLang(en ? "vi" : "en")}>
      <span aria-hidden>{en ? "VI" : "EN"}</span>
    </button>
  );
}

/** Đổi tài khoản: nguyên mẫu không có đăng nhập, người xem chọn một trong các tài khoản mẫu. */
export function UserMenu({ users, me, onSwitch }) {
  const ref = useRef(null);
  useDismiss(ref);
  return (
    <details className="rail-user" ref={ref}>
      <summary className="account" aria-label={`${t("Tài khoản", "Account")}: ${me.full_name}`}>
        <span className="avatar" aria-hidden>{initial(me.full_name)}</span>
        <span className="account-name">{me.full_name}<small>{ROLE[me.role]}</small></span>
      </summary>
      <div className="popover">
        <div className="nav-title">{t("Xem với tài khoản", "View as")}</div>
        {users.map((u) => (
          <button key={u.id} type="button" className={u.id === me.id ? "" : "ghost"} aria-pressed={u.id === me.id}
                  onClick={() => { ref.current.open = false; onSwitch(u.id); }}>
            {u.full_name}<small>{ROLE[u.role]}</small>
          </button>
        ))}
      </div>
    </details>
  );
}

function Settings() {
  const ref = useRef(null);
  useDismiss(ref);
  return (
    <details className="preferences" ref={ref}>
      <summary className="side-link" title={t("Cài đặt giao diện", "Appearance")}>
        <Icon name="settings" /><span>{t("Cài đặt giao diện", "Appearance")}</span>
      </summary>
      <div className="popover">
        <div>{t("Ngôn ngữ", "Language")}<LangSwitch className="pref-control" /></div>
        <div>{t("Chế độ tối", "Dark mode")}<ThemeSwitch className="pref-control" /></div>
      </div>
    </details>
  );
}

function Navigation({ pid, project, onClose }) {
  const groups = [
    [t("Đề tài hiện tại", "Current project"), [
      ["overview", t("Tổng quan", "Overview")],
      ["findings", t("Phát hiện", "Findings"), project?.signals_pending],
      ["plan", t("Kế hoạch", "Plan")],
    ]],
    [t("Bằng chứng", "Evidence"), [
      ["claims", t("Báo cáo", "Reports")],
      ["evidence", t("Liên kết bằng chứng", "Evidence links"), project?.proposed_links],
      ["artifacts", t("Sản phẩm", "Artifacts")],
    ]],
    [t("Theo dõi", "Tracking"), [
      ["history", t("Lịch sử", "History")],
      ["evaluation", t("Đánh giá", "Evaluation")],
    ]],
  ];
  return (
    <>
      <div className="side-brand">
        <Brand onClick={onClose} />
        {onClose && <button className="ghost" onClick={onClose} aria-label={t("Đóng", "Close")}><Icon name="close" /></button>}
      </div>
      <nav className="side-nav" aria-label={t("Điều hướng chính", "Main navigation")} onClick={(e) => e.target.closest("a") && onClose?.()}>
        <NavLink end to="/projects" className="side-link" title={t("Tất cả đề tài", "All projects")}><FolderIcon /><span>{t("Tất cả đề tài", "All projects")}</span></NavLink>
        {pid && groups.map(([name, links]) => (
          <div key={name} className="side-group">
            <h3>{name}</h3>
            {links.map(([key, label, count]) => (
              <NavLink key={key} className="side-link" title={label} aria-label={label} end={key === "overview"}
                       to={`/p/${pid}` + (key === "overview" ? "" : "/" + key)}>
                <Icon name={key} /><span>{label}</span>{count > 0 && <b>{count}</b>}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <Settings />
    </>
  );
}

export default function Rail({ pid, project, header, children }) {
  const [compact, setCompact] = useState(() => {
    try { return localStorage.getItem("egrs-sidebar") === "compact"; } catch { return false; }
  });
  const dialog = useRef(null);
  const location = useLocation();
  const [mobile, setMobile] = useState(() => window.matchMedia("(max-width: 960px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 960px)");
    const resize = () => setMobile(media.matches);
    media.addEventListener("change", resize);
    return () => media.removeEventListener("change", resize);
  }, []);
  useEffect(() => { dialog.current?.close(); }, [location.pathname]);
  const toggle = () => {
    setCompact(!compact);
    try { localStorage.setItem("egrs-sidebar", compact ? "wide" : "compact"); } catch { /* Chỉ lưu trong phiên. */ }
  };
  const props = { pid, project };
  return (
    <div className={compact ? "app compact-nav" : "app"}>
      {!mobile ? <aside className="sidebar"><Navigation {...props} /></aside> :
      <dialog aria-label={t("Điều hướng", "Navigation")} ref={dialog} className="mobile-nav" onClick={(e) => {
        if (e.target === dialog.current) dialog.current.close();
      }}>
        <div className="sidebar"><Navigation {...props} onClose={() => dialog.current.close()} /></div>
      </dialog>}
      <div className="workspace">
        <header className="topbar">
          <button className="ghost desktop-toggle" aria-label={t("Thu gọn thanh bên", "Collapse sidebar")} aria-pressed={compact} onClick={toggle}><Icon name="panel" /></button>
          <button className="ghost mobile-toggle" aria-label={t("Mở điều hướng", "Open navigation")} onClick={() => dialog.current?.showModal()}><Icon name="menu" /></button>
          {header}
        </header>
        {children}
      </div>
    </div>
  );
}
