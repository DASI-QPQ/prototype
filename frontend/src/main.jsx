import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "./styles.css";
import ProjectBand from "./components/ProjectBand";
import Rail from "./components/Rail";
import { ErrorBox, Loading, useLoad } from "./components/ui";
import { api, currentUserId, setCurrentUserId } from "./lib/api";
import { getLang, t } from "./lib/i18n";
import { Session } from "./lib/session";
import Projects from "./pages/Projects";
import Overview from "./pages/Overview";
import Findings from "./pages/Findings";
import Claims from "./pages/Claims";
import Evidence from "./pages/Evidence";
import Artifacts, { ArtifactDetail } from "./pages/Artifacts";
import Plan from "./pages/Plan";
import History from "./pages/History";
import Trace from "./pages/Trace";
import Evaluation from "./pages/Evaluation";

function Shell() {
  const users = useLoad(() => api.get("/users"), []);
  const [uid, setUid] = useState(currentUserId());
  const [project, setProject] = useState(null);
  const [tick, setTick] = useState(0);
  const loc = useLocation();
  const pid = (loc.pathname.match(/^\/p\/(\d+)/) || [])[1];

  useEffect(() => {
    if (!pid) return setProject(null);
    let active = true;
    api.get(`/projects/${pid}`)
      .then((data) => { if (active) setProject(data); })
      .catch(() => { if (active) setProject(null); });
    return () => { active = false; };
  }, [pid, uid, tick]);

  if (users.error) return <main className="main"><ErrorBox error={users.error} retry={users.reload} /></main>;
  if (!users.data) return <main className="main"><Loading /></main>;

  const me = users.data.find((u) => String(u.id) === String(uid)) || users.data[0];
  const role = project?.my_role || me?.role;
  const switchUser = (id) => {
    setProject(null);
    setCurrentUserId(id);
    setUid(id);
  };
  const refresh = () => setTick((n) => n + 1);

  return (
    <Session.Provider value={{ me, role, project, refresh, tick }}>
      <a className="skip-link" href="#main">{t("Bỏ qua điều hướng", "Skip navigation")}</a>
      <Rail pid={pid} project={project} header={
        <ProjectBand project={pid ? project : null} users={users.data} me={me} onSwitch={switchUser} />
      }>
        <main className="main" id="main" tabIndex={-1} key={[uid, pid].join(":")}>
          <Routes>
            <Route path="/" element={<Navigate to="/projects" replace />} />
            <Route path="/projects" element={<Projects />} />
            <Route path="/p/:pid" element={<Overview />} />
            <Route path="/p/:pid/findings" element={<Findings />} />
            <Route path="/p/:pid/findings/:fid" element={<Findings />} />
            <Route path="/p/:pid/claims" element={<Claims />} />
            <Route path="/p/:pid/evidence" element={<Evidence />} />
            <Route path="/p/:pid/artifacts" element={<Artifacts />} />
            <Route path="/p/:pid/artifacts/:aid" element={<ArtifactDetail />} />
            <Route path="/p/:pid/plan" element={<Plan />} />
            <Route path="/p/:pid/history" element={<History />} />
            <Route path="/p/:pid/trace/:otype/:oid" element={<Trace />} />
            <Route path="/p/:pid/evaluation" element={<Evaluation />} />
          </Routes>
        </main>
      </Rail>
    </Session.Provider>
  );
}

function App() {
  // Đổi ngôn ngữ: vẽ lại toàn bộ khung (key) để mọi chuỗi t() và bảng từ vựng lấy bản mới.
  const [lang, setLang] = useState(getLang());
  useEffect(() => {
    document.title = t("EGRS – Nguyên mẫu giám sát đề tài dựa trên bằng chứng", "EGRS – Evidence-grounded research supervision prototype");
  }, [lang]);
  useEffect(() => {
    const on = () => setLang(getLang());
    window.addEventListener("egrs-lang", on);
    return () => window.removeEventListener("egrs-lang", on);
  }, []);
  return (
    <BrowserRouter>
      <Shell key={lang} />
    </BrowserRouter>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
