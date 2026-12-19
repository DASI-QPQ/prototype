/*
  Song ngữ giao diện Việt/Anh, không dùng thư viện.
  - Chuỗi viết tại chỗ theo cặp: t("Phát hiện", "Findings"). Tiếng Việt là mặc định và là bản gốc.
  - Bảng từ vựng (vocab.js) khai báo cặp [vi, en] ở lá; localize() trả về object thường,
    được ghi đè tại chỗ khi đổi ngôn ngữ để Object.entries và tra cứu theo khóa vẫn chạy.
  - Đổi ngôn ngữ phát sự kiện "egrs-lang"; App gắn key={lang} cho Shell nên cả cây vẽ lại.
  Chỉ dịch giao diện: văn bản do backend sinh (tiêu đề phát hiện, đề xuất, căn cứ…) giữ nguyên.
*/
const KEY = "egrs-lang";
const tables = [];

function stored() {
  try {
    const v = localStorage.getItem(KEY);
    return v === "en" || v === "vi" ? v : null;
  } catch {
    return null;
  }
}

let lang = stored() || "vi";
document.documentElement.lang = lang;

export const getLang = () => lang;
export const isEn = () => lang === "en";

/** Chọn chuỗi theo ngôn ngữ hiện tại. Thiếu bản tiếng Anh thì dùng tiếng Việt. */
export const t = (vi, en) => (lang === "en" && en != null ? en : vi);

const pick = (node) =>
  Array.isArray(node) ? t(node[0], node[1]) : Object.fromEntries(Object.entries(node).map(([k, v]) => [k, pick(v)]));

/** Bảng song ngữ: lá là [vi, en]. Trả về object thường theo ngôn ngữ hiện tại, tự cập nhật khi đổi ngôn ngữ. */
export function localize(source) {
  const target = pick(source);
  tables.push([target, source]);
  return target;
}

export function setLang(next) {
  if (next === lang) return;
  lang = next;
  try { localStorage.setItem(KEY, next); } catch { /* chế độ riêng tư: chỉ áp trong phiên */ }
  document.documentElement.lang = next;
  tables.forEach(([target, source]) => Object.assign(target, pick(source)));
  window.dispatchEvent(new Event("egrs-lang"));
}

/** Locale cho Intl (ngày giờ). */
export const locale = () => (lang === "en" ? "en-GB" : "vi-VN");
