import { Link } from "react-router-dom";
import { t } from "../lib/i18n";

export default function Brand({ onClick }) {
  return (
    <Link className="brand" to="/projects" aria-label={t("EGRS, về danh sách đề tài", "EGRS, back to projects")} onClick={onClick}>
      <img src="/favicon.svg" width="40" height="40" alt="" />
      <strong>EGRS</strong>
    </Link>
  );
}
