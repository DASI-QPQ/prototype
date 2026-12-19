import { expect, test } from "@playwright/test";

const asUser = (page, id) => page.addInitScript((uid) => localStorage.setItem("egrs-user", String(uid)), id);

test.describe.configure({ mode: "serial" });

test("đề tài: bốn tài khoản, chủ đề tài và đổi tài khoản", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/projects$/);
  const card = page.locator(".project-card");
  await expect(card).toHaveCount(1);
  await expect(card.locator(".member-list li")).toHaveText([
    "Nguyễn Văn An Giảng viên hướng dẫn (supervisor), chủ đề tài", "Bùi Nhật Quí Sinh viên (supervisee)", "Trần Kiến Quốc Sinh viên (supervisee)", "Nguyễn Tấn Phúc Sinh viên (supervisee)",
  ]);
  await page.locator(".rail-user summary").click();
  await page.getByRole("button", { name: /Nguyễn Tấn Phúc/ }).click();
  await expect(page.locator(".rail-user summary")).toContainText("Nguyễn Tấn Phúc");
  await expect(card).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Phát lại kịch bản mẫu" })).toHaveCount(0);
});

test("tổng quan: ma trận ba góc nhìn và ngăn chi tiết T3", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1");
  await expect(page.getByRole("heading", { name: /Phân loại văn bản tiếng Việt/ })).toBeVisible();
  await page.getByText("Huấn luyện mô hình cơ sở").first().click();
  await expect(page).toHaveURL(/obj=task%3A3|obj=task:3/);
  const drawer = page.locator(".drawer");
  await expect(drawer.getByText("OS – theo bằng chứng")).toBeVisible();
  await expect(drawer.getByText("Bị bác bỏ").first()).toBeVisible();
  await expect(drawer.getByText("MR4")).toBeVisible();
});

test("liên kết: giảng viên xác nhận một đề xuất", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1/evidence");
  const confirm = page.getByRole("button", { name: "Xác nhận", exact: true }).first();
  await expect(confirm).toBeVisible();
  await confirm.click();
  await expect(page.getByText("Đã xác nhận liên kết.")).toBeVisible();
});

test("báo cáo: sinh viên tách nhận định rồi nộp", async ({ page }) => {
  await asUser(page, 2);
  await page.goto("/p/1/claims");
  await page.getByPlaceholder("Kỳ 7 (ngày 71–84)").fill("Kỳ 6 (ngày 71–84)");
  await page.locator("textarea").first().fill("Đã hoàn thành giao diện demo T6.");
  await page.getByRole("button", { name: "Tách nhận định" }).click();
  await expect(page.getByText("Từ câu:")).toBeVisible();
  await page.getByRole("button", { name: "Nộp báo cáo" }).click();
  await expect(page.getByText("Đã nộp báo cáo.", { exact: false })).toBeVisible();
  await expect(page.getByText("Kỳ 6 (ngày 71–84)")).toBeVisible();
});

test("phát hiện: giảng viên ghi quyết định cho MR4", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1/findings");
  await page.locator("li", { hasText: "MR4" }).first().click();
  await page.getByPlaceholder("Ví dụ: hẹn trao đổi trong buổi họp tuần sau").fill("Trao đổi trong buổi họp tuần sau");
  await page.getByRole("button", { name: "Xác nhận phát hiện" }).click();
  await expect(page.getByText("Đã xác nhận phát hiện và ghi quyết định.")).toBeVisible();
});

test("truy vết: đồ thị phát hiện dẫn tới phiên bản sản phẩm", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1/findings");
  await page.locator("li", { hasText: "MR4" }).first().click();
  await page.getByRole("button", { name: "Hiện đồ thị" }).click();
  await expect(page.locator(".trace-node").first()).toBeVisible();
  await expect(page.locator(".trace-node", { hasText: "Phiên bản" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Phóng to" }).click();
  await expect(page.getByText("125%")).toBeVisible();
  await page.getByRole("button", { name: "Danh sách", exact: true }).click();
  await expect(page.locator(".trace-list")).toContainText("Phiên bản");
  await expect(page.locator(".trace-list")).not.toContainText(/wasGeneratedBy|wasDerivedFrom|appliedRule/);
});

test("lọc ma trận, mở bằng bàn phím và xem lại lịch sử", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1");
  const other = page.locator(".matrix tbody tr", { hasText: "Mô-đun tiền xử lý văn bản" });
  await expect(other.first()).toBeVisible();
  await page.getByRole("searchbox").fill("T3");
  await expect(other).toHaveCount(0);
  const task = page.locator(".matrix tbody tr", { hasText: "Huấn luyện mô hình cơ sở" }).first();
  await task.press("Enter");
  await expect(page.locator(".drawer")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".drawer")).toBeHidden();
  await expect(page.getByRole("searchbox")).toHaveValue("T3");
  await page.getByRole("button", { name: "Xem lại theo thời gian" }).click();
  await page.getByRole("slider").press("PageDown");
  await expect(page.locator(".issue")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Tính lại ngay" })).toBeDisabled();
  await page.getByRole("button", { name: "Về hiện tại" }).click();
  await expect(page.locator(".issue")).toHaveCount(3);
});

test("thu gọn thanh bên và giữ tùy chọn khi chuyển sang điện thoại", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1");
  await page.locator(".desktop-toggle").click();
  await page.locator(".preferences summary").click();
  await page.getByRole("switch", { name: "Chế độ tối" }).click();
  await page.reload();
  await expect(page.locator(".desktop-toggle")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".mobile-toggle").click();
  await expect(page.locator(".mobile-nav")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("link", { name: "Kế hoạch", exact: true }).click();
  await expect(page).toHaveURL(/plan$/);
  await expect(page.locator(".mobile-nav")).toBeHidden();
});

test("sinh viên xem phát hiện nhưng không có quyền xác nhận", async ({ page }) => {
  await asUser(page, 2);
  await page.goto("/p/1/findings");
  await page.locator("li", { hasText: "MR4" }).first().click();
  await expect(page.getByRole("button", { name: "Hiện đồ thị" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Xác nhận phát hiện" })).toHaveCount(0);
});

test("phát hiện chờ xem xét: kết quả vẫn hiện sau khi mục rời danh sách", async ({ page }) => {
  await asUser(page, 1);
  await page.goto("/p/1/findings?review=pending");
  const title = page.locator(".split h2");
  await expect(title).toBeVisible();
  const items = page.locator(".split .list > li");
  const before = await items.count();
  const basis = page.locator(".split h2 + div");
  const object = await basis.innerText();
  await page.getByRole("button", { name: "Xác nhận phát hiện" }).click();
  await expect(items).toHaveCount(before - 1);
  await expect(page.getByText("Đã xác nhận phát hiện và ghi quyết định.")).toBeVisible();
  await expect(basis).toHaveText(object);
});

test("sinh viên không gỡ được bằng chứng đang có hiệu lực", async ({ page }) => {
  await asUser(page, 2);
  await page.goto("/p/1/evidence?tab=confirmed");
  const refuting = page.locator(".ev", { hasText: "không đáp ứng" });
  await expect(refuting.first()).toBeVisible();
  await expect(refuting.getByRole("button", { name: "Bác bỏ" })).toHaveCount(0);
});
