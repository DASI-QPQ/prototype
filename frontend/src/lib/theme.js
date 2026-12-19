import { useEffect, useState } from "react";

/*
  Chế độ sáng/tối. Lựa chọn của người dùng lưu ở localStorage("egrs-theme");
  chưa chọn thì theo prefers-color-scheme của hệ điều hành.
  index.html áp chế độ trước khi vẽ trang để không nháy.
*/
const KEY = "egrs-theme";
const META = { light: "#f5f7fa", dark: "#0f172a" };

function stored() {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

function systemTheme() {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function apply(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", META[theme]);
}

export function useTheme() {
  const [theme, setState] = useState(() => document.documentElement.dataset.theme || stored() || systemTheme());
  useEffect(() => apply(theme), [theme]);
  const setTheme = (next) => {
    try { localStorage.setItem(KEY, next); } catch { /* chế độ riêng tư: chỉ áp trong phiên */ }
    setState(next);
  };
  return [theme, setTheme];
}
