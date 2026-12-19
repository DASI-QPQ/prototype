import { t } from "./i18n";

const BASE = "/api";

/** Nguyên mẫu không có đăng nhập: tài khoản đang chọn được gửi kèm mỗi lời gọi qua X-User-Id. */
export function currentUserId() {
  return localStorage.getItem("egrs-user") || "1";
}

export function setCurrentUserId(id) {
  localStorage.setItem("egrs-user", String(id));
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : detail?.errors?.join("; ") || `${t("Lỗi", "Error")} ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

async function request(method, path, body, params) {
  const url = new URL(BASE + path, window.location.origin);
  Object.entries(params || {}).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && url.searchParams.set(k, v));
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "X-User-Id": currentUserId() },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? text);
  return data;
}

export const api = {
  get: (p, params) => request("GET", p, undefined, params),
  post: (p, body, params) => request("POST", p, body ?? {}, params),
};
