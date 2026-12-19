// Từ vựng hiển thị: tên theo cách người dùng hiểu, giữ mã gốc ở chú thích. Mỗi lá là cặp [tiếng Việt, tiếng Anh].
import { localize, locale } from "./i18n";

export const PROGRESS = localize({
  NOT_STARTED: ["Chưa bắt đầu", "Not started"],
  IN_PROGRESS: ["Đang thực hiện", "In progress"],
  COMPLETED: ["Hoàn thành", "Completed"],
  UNKNOWN: ["Chưa xác định", "Unknown"],
});

export const VERIFICATION = localize({
  SUPPORTED: ["Có căn cứ", "Supported"],
  REFUTED: ["Bị bác bỏ", "Refuted"],
  INSUFFICIENT: ["Chưa đủ căn cứ", "Insufficient evidence"],
  CONFLICTING: ["Mâu thuẫn", "Conflicting"],
});

export const REASON = localize({
  NO_EVIDENCE: ["chưa có bằng chứng", "no evidence yet"],
  PARTIAL_SUPPORT: ["mới có căn cứ một phần", "only partially supported"],
  GOAL_NOT_ASSESSED: ["chưa đánh giá mức đạt mục tiêu", "goal attainment not assessed"],
});

export const DISC = localize({
  CONSISTENT: ["Khớp", "Consistent"],
  BEHIND: ["Chậm hơn", "Behind"],
  AHEAD: ["Nhanh hơn", "Ahead"],
  UNDETERMINED: ["Chưa so được", "Undetermined"],
});

export const PERSPECTIVE = localize({
  ES: { short: ["Kế hoạch", "Plan"], long: ["ES – theo kế hoạch", "ES – expected (plan)"] },
  RS: { short: ["Báo cáo", "Report"], long: ["RS – theo báo cáo", "RS – reported"] },
  OS: { short: ["Bằng chứng", "Evidence"], long: ["OS – theo bằng chứng", "OS – observed (evidence)"] },
});

export const PAIRS = ["ES-RS", "ES-OS", "RS-OS"];
export const PAIR_LABEL = localize({
  "ES-RS": ["Kế hoạch ↔ Báo cáo", "Plan ↔ Report"],
  "ES-OS": ["Kế hoạch ↔ Bằng chứng", "Plan ↔ Evidence"],
  "RS-OS": ["Báo cáo ↔ Bằng chứng", "Report ↔ Evidence"],
});

export const LINK_TYPE = localize({
  reports_on: ["nói về", "reports on"],
  supports: ["ủng hộ", "supports"],
  refutes: ["bác bỏ", "refutes"],
  satisfies: ["đáp ứng", "satisfies"],
  violates: ["không đáp ứng", "violates"],
  relates_to: ["liên quan tới", "relates to"],
});

export const LINK_STATUS = localize({
  PROPOSED: ["Chờ xác nhận", "Awaiting confirmation"],
  CONFIRMED: ["Đã xác nhận", "Confirmed"],
  REJECTED: ["Đã bác bỏ", "Rejected"],
});
export const METHOD = localize({ RULE: ["Quy tắc", "Rule"], LLM: ["Đề xuất tự động", "Automatic suggestion"], MANUAL: ["Người khai báo", "Declared by user"] });
export const SEVERITY = localize({ high: ["Cần xử lý", "Action needed"], warning: ["Cảnh báo", "Warning"], info: ["Thông tin", "Info"] });
export const ROLE = localize({ supervisor: ["Giảng viên hướng dẫn (supervisor)", "Supervisor"], supervisee: ["Sinh viên (supervisee)", "Supervisee"] });
export const REVIEW = localize({ PENDING: ["Chưa xem xét", "Not reviewed"], CONFIRMED: ["Đã xác nhận", "Confirmed"], REJECTED: ["Đã bác bỏ", "Rejected"] });
export const CONF = localize({ HIGH: ["tin cậy cao", "high confidence"], MEDIUM: ["tin cậy trung bình", "medium confidence"], LOW: ["tin cậy thấp", "low confidence"] });

export const DECISION = localize({
  ACCEPT: ["Chấp nhận kết quả", "Accept the result"],
  REQUEST_EVIDENCE: ["Yêu cầu bổ sung bằng chứng", "Request more evidence"],
  ADJUST_PLAN: ["Điều chỉnh kế hoạch", "Adjust the plan"],
  DISCUSS: ["Trao đổi với sinh viên", "Discuss with the student"],
  DISMISS: ["Bỏ qua", "Dismiss"],
});

export const OBJ_TYPE = localize({
  project: ["Đề tài", "Project"],
  goal: ["Mục tiêu", "Goal"],
  milestone: ["Mốc", "Milestone"],
  task: ["Công việc", "Task"],
  criterion: ["Tiêu chí", "Criterion"],
  atomic_claim: ["Nhận định", "Claim"],
  evidence: ["Bằng chứng", "Evidence"],
  artifact: ["Sản phẩm", "Artifact"],
  artifact_version: ["Phiên bản sản phẩm", "Artifact version"],
  trace_link: ["Liên kết", "Link"],
  verification_result: ["Kết quả kiểm chứng", "Verification result"],
  state: ["Trạng thái", "State"],
  signal_record: ["Phát hiện", "Finding"],
  discrepancy: ["Sai lệch", "Discrepancy"],
  activity: ["Lần chạy", "Run"],
  agent: ["Tác nhân", "Agent"],
  report: ["Báo cáo", "Report"],
  rule: ["Quy tắc", "Rule"],
  decision: ["Quyết định", "Decision"],
  plan_version: ["Phiên bản kế hoạch", "Plan version"],
  state_snapshot: ["Ảnh chụp trạng thái", "State snapshot"],
});

export const ARTIFACT_TYPE = localize({
  commit: ["Commit", "Commit"],
  source_file: ["Mã nguồn", "Source file"],
  test_run: ["Lần chạy kiểm thử", "Test run"],
  document: ["Tài liệu", "Document"],
  dataset: ["Dữ liệu", "Dataset"],
  result_table: ["Bảng kết quả", "Result table"],
  meeting_minutes: ["Biên bản họp", "Meeting minutes"],
  issue: ["Issue", "Issue"],
  notebook: ["Notebook", "Notebook"],
  experiment_log: ["Nhật ký thực nghiệm", "Experiment log"],
  slide: ["Slide", "Slide"],
  proposal: ["Đề cương", "Proposal"],
  pull_request: ["Pull request", "Pull request"],
});

export const EVENT = localize({
  PlanChanged: ["Kế hoạch thay đổi", "Plan changed"],
  ReportSubmitted: ["Nộp báo cáo", "Report submitted"],
  ArtifactVersionCollected: ["Thu phiên bản sản phẩm", "Artifact version collected"],
  LinkProposed: ["Đề xuất liên kết", "Link proposed"],
  LinkConfirmed: ["Xác nhận liên kết", "Link confirmed"],
  LinkRejected: ["Bác bỏ liên kết", "Link rejected"],
  LinkClosed: ["Đóng liên kết", "Link closed"],
  LinkRecheckMarked: ["Liên kết cần kiểm tra lại", "Link marked for recheck"],
  VerificationCompleted: ["Kiểm chứng xong", "Verification completed"],
  StateChanged: ["Trạng thái thay đổi", "State changed"],
  SnapshotTaken: ["Chụp trạng thái", "Snapshot taken"],
  SignalRaised: ["Có phát hiện mới", "Finding raised"],
  ReviewRecorded: ["Ghi nhận xem xét", "Review recorded"],
});

const DATE = { day: "2-digit", month: "2-digit", year: "numeric" };
const DATE_TIME = { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" };
export const date = (s) => (s ? new Intl.DateTimeFormat(locale(), DATE).format(new Date(s)) : "–");
export const dateTime = (s) => (s ? new Intl.DateTimeFormat(locale(), DATE_TIME).format(new Date(s)) : "–");

const CODE_TEXT = localize({
  NO_EVIDENCE: ["chưa có bằng chứng", "no evidence yet"],
  PARTIAL_SUPPORT: ["căn cứ một phần", "partial support"],
  GOAL_NOT_ASSESSED: ["chưa đánh giá mức đạt mục tiêu", "goal attainment not assessed"],
});
/** Đổi mã trạng thái trong nhãn do máy chủ trả về sang lời hiển thị. */
export const humanize = (s) => (s || "").replace(
  /\b(NOT_STARTED|IN_PROGRESS|COMPLETED|UNKNOWN|SUPPORTED|REFUTED|INSUFFICIENT|CONFLICTING|CONSISTENT|BEHIND|AHEAD|UNDETERMINED|NO_EVIDENCE|PARTIAL_SUPPORT|GOAL_NOT_ASSESSED)\b/g,
  (m) => PROGRESS[m] || VERIFICATION[m] || DISC[m] || CODE_TEXT[m] || m,
);

/** Quan hệ nguồn gốc (PROV và quan hệ riêng của EGRS). */
export const REL = localize({
  wasGeneratedBy: ["được tạo bởi lần chạy", "generated by run"],
  used: ["đã dùng", "used"],
  wasDerivedFrom: ["dẫn xuất từ", "derived from"],
  wasAttributedTo: ["quy cho", "attributed to"],
  specializationOf: ["là phiên bản của", "is a version of"],
  wasRevisionOf: ["là bản sửa của", "is a revision of"],
  wasInvalidatedBy: ["bị thay thế bởi", "superseded by"],
  wasInformedBy: ["dùng kết quả của lần chạy", "informed by run"],
  hadMember: ["gồm", "includes"],
  wasAssociatedWith: ["do tác nhân thực hiện", "performed by agent"],
  actedOnBehalfOf: ["thay mặt", "on behalf of"],
  appliedRule: ["áp dụng quy tắc", "applied rule"],
  hasDecision: ["có quyết định", "has decision"],
  aboutObject: ["về đối tượng", "about object"],
  usedClaim: ["dùng nhận định", "used claim"],
  usedSupportingResult: ["dùng kết quả ủng hộ", "used supporting result"],
  usedRefutingResult: ["dùng kết quả bác bỏ", "used refuting result"],
  usedSupportingLink: ["dùng liên kết ủng hộ", "used supporting link"],
  usedRefutingLink: ["dùng liên kết bác bỏ", "used refuting link"],
  usedRelatedLink: ["dùng liên kết liên quan", "used related link"],
  aggregates: ["tổng hợp từ", "aggregated from"],
  compares: ["so sánh", "compares"],
  verifies: ["kiểm chứng nhận định", "verifies claim"],
  supportedBy: ["được ủng hộ bởi", "supported by"],
  refutedBy: ["bị bác bỏ bởi", "refuted by"],
  reportsOn: ["nói về", "reports on"],
  source: ["nguồn", "source"],
  target: ["đích", "target"],
});
