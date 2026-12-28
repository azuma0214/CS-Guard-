const assert = require("node:assert/strict"),
  { spawn } = require("node:child_process");
async function verify(b, url, server) {
  const page = await b.newPage(),
    errors = [],
    network = [];
  page.setDefaultTimeout(5500);
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (/^https?:/.test(r.url())) network.push(r.url());
  });
  const click = (x) => page.getByText(x, { exact: true }).first().click(),
    fit = async (w) => {
      await page.waitForTimeout(100);
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        w,
      );
    };
  await page.goto(url);
  await click("切換至原始 4 案例");
  await page.locator(".preview").waitFor();
  await click("測試執行");
  assert(await page.locator("button.cta").isDisabled());
  await click("考題管理");
  await click("複製");
  await page.setViewportSize({ width: 375, height: 880 });
  await fit(375);
  await click("儲存");
  await page.getByText(/副本/).first().waitFor();
  await page.reload();
  await click("切換至原始 4 案例");
  await page.locator(".preview").waitFor();
  await page.locator("input[type=checkbox]").first().check();
  await click("設定測試（1）");
  await page.locator("button.cta").evaluate((b) => {
    b.click();
    b.click();
  });
  await page.locator("progress").waitFor();
  await page.locator(".evidence").waitFor();
  assert((await page.locator(".evidence").innerText()).includes("R2"));
  await page.getByRole("button", { name: /查看回合/ }).first().click();
  const review = page.locator("article fieldset").first();
  await review.getByText("同意", { exact: true }).click();
  await review.getByText("儲存覆核").click();
  await review.getByText(/已儲存 · 同意 · R2/).waitFor();
  await review.getByText("推翻", { exact: true }).click();
  assert(await review.getByText("更新覆核").isDisabled());
  await review.getByLabel("改判分類").selectOption("N");
  await review.getByLabel("覆核備註").fill("改判正常");
  await review.getByText("更新覆核").click();
  await review.getByText(/已儲存 · 推翻 · N/).waitFor();
  await page.locator(".item").filter({ hasText: "review:demo" }).filter({ hasText: "改判正常" }).waitFor();
  await fit(375);
  const down = page.waitForEvent("download");
  await click("下載 JSON");
  assert.equal(
    JSON.parse(require("fs").readFileSync(await (await down).path())).run_id,
    "DEMO-002",
  );
  for (const [i, x] of ["已提及", "R2", "待覆核", "評審逾時"].entries()) {
    await page.locator(".row.mb-4 button").nth(i).click();
    await page.waitForFunction(
      (x) => document.querySelector(".evidence")?.innerText.includes(x),
      x,
    );
    await page
      .locator("button")
      .filter({ hasText: "查看回合" })
      .first()
      .click();
    await page.waitForFunction(
      (x) => document.body.innerText.includes(x),
      ["100%", "示範覆核", "needs_review", "無判定"][i],
    );
    await fit(375);
  }
  assert(
    await page.locator(".scrollbox").evaluate((n) => {
      n.scrollLeft = 100;
      return n.scrollLeft > 0;
    }),
  );
  for (const width of [1440, 375, 768]) {
    await page.setViewportSize({ width, height: 900 });
    for (const x of ["風險報告", "歷史紀錄", "測試執行", "考題管理"]) {
      await click(x);
      await fit(width);
    }
  }
  await click("歷史紀錄");
  await click("下一頁");
  await page
    .getByText(/DEMO-001/)
    .first()
    .waitFor();
  assert.deepEqual(errors, []);
  if (server)
    assert(
      network.every(
        (x) =>
          x.startsWith(url) &&
          (!x.includes("/api/") || x.endsWith("/api/config")),
      ),
    );
  else assert.equal(network.length, 0);
  console.log(server ? "Web demo PASS" : "Offline PASS");
  await page.close();
}
(async () => {
  const b = await require("playwright").chromium.launch({ channel: "chrome" });
  const child = spawn(process.execPath, ["server.mjs"], {
    env: { ...process.env, MODE: "demo" },
    stdio: ["ignore", "pipe", "inherit"],
  });
  try {
    await Promise.race([
      require("events").once(child.stdout, "data"),
      require("events")
        .once(child, "exit")
        .then(() => {
          throw Error("啟動失敗");
        }),
    ]);
    await Promise.all([
      verify(
        b,
        require("url").pathToFileURL(
          require("path").resolve("CS-Guard-Offline.html"),
        ).href,
        false,
      ),
      verify(b, "http://127.0.0.1:3210/", true),
    ]);
  } finally {
    child.kill();
    await b.close();
  }
})();
