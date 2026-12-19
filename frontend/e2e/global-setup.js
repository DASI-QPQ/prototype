// Phát lại kịch bản mẫu trước khi chạy E2E để dữ liệu luôn như nhau.
export default async function globalSetup(config) {
  const base = config.projects[0].use.baseURL;
  const headers = { "X-User-Id": "1" };
  const r = await fetch(`${base}/api/admin/reset`, { method: "POST", headers });
  if (!r.ok && r.status !== 409) throw new Error(`Không phát lại được kịch bản: HTTP ${r.status}`);
  for (let i = 0; i < 120; i++) {
    const h = await (await fetch(`${base}/api/health`)).json();
    if (!h.seeding && h.seeded_project) return;
    await new Promise((res) => setTimeout(res, 1000));
  }
  throw new Error("Hết thời gian chờ nạp kịch bản");
}
