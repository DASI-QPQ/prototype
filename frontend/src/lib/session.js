import { createContext, useContext } from "react";

export const Session = createContext(null);
export const useSession = () => useContext(Session);

/** Tài khoản kho mã (sv-a…) → họ tên thành viên; người ngoài đề tài giữ nguyên tên tài khoản. */
export function useAuthorName() {
  const { project } = useSession();
  return (login) => project?.members.find((m) => m.user.github_login === login)?.user.full_name || login;
}
