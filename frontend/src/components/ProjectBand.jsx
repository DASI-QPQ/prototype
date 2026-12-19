import { Link } from "react-router-dom";
import { t } from "../lib/i18n";
import { date } from "../lib/vocab";
import { UserMenu } from "./Rail";

export default function ProjectBand({ project, ...account }) {
  return (
    <>
      <nav className="breadcrumb" aria-label={t("Vị trí", "Breadcrumb")}>
        <Link to="/projects">{t("Đề tài", "Projects")}</Link>
        {project && <>
          <span aria-hidden>/</span>
          <div className="project-title">
            <h1 title={project.title}>{project.title}</h1>
            <span className="project-info">
              <span>{t("Chủ đề tài", "Owner")}: {project.owner.full_name}</span>
              <span>{date(project.start_date)} – {date(project.end_date)}</span>
              <span>{project.members.length} {t("thành viên", project.members.length === 1 ? "member" : "members")}</span>
            </span>
          </div>
        </>}
      </nav>
      <span className="chip" title={t("Báo cáo, commit và sai lệch trong nguyên mẫu được dựng để kiểm thử, không phản ánh công việc thật của người có tên trong tài khoản mẫu.",
        "Reports, commits and discrepancies in this prototype were made up for testing; they do not reflect the real work of the people named in the sample accounts.")}>{t("Dữ liệu mô phỏng", "Simulated data")}</span>
      <UserMenu {...account} />
    </>
  );
}
