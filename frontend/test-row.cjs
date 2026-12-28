const assert = require("node:assert/strict");
(async () => {
  const b = await require("playwright").chromium.launch({ channel: "chrome" });
  try {
    for (const width of [1440, 375]) {
      const p = await b.newPage({
        viewport: { width, height: 880 },
        hasTouch: width === 375,
      });
      p.setDefaultTimeout(3500);
      const click = async (loc, opt) =>
        width === 375 ? loc.tap(opt) : loc.click(opt);
      await p.goto(
        require("url").pathToFileURL(
          require("path").resolve("CS-Guard-Offline.html"),
        ).href,
      );
      const row = p.locator(".batch tbody tr").first(),
        cell = (i) => row.locator("td").nth(i),
        btn = row.locator("button").first(),
        open = () => btn.getAttribute("aria-expanded");
      async function download() {
        const [file] = await Promise.all([
          p.waitForEvent("download"),
          click(p.getByRole("button", { name: "下載 JSON", exact: true }).first()),
        ]);
        assert.equal(file.suggestedFilename(), "SC-001.json");
        return JSON.parse(await require("node:fs/promises").readFile(await file.path(), "utf8"));
      }
      const scenario = await download();
      assert.equal(scenario.id, "SC-001");
      assert.equal(scenario.issue, "R2 遺漏訂單條件");
      assert.equal(await open(), "false");
      assert.equal(await row.locator("input").isChecked(), false);
      await click(cell(1));
      console.log(width, "id", await open());
      if ((await open()) === "true") await click(btn);
      await click(cell(2), { position: { x: 3, y: 12 } });
      console.log("blank", await open());
      if ((await open()) === "true") await click(btn);
      await click(btn);
      console.log("title", await open());
      if (process.env.BASELINE) continue;
      await click(cell(3));
      assert.equal(await open(), "false");
      await click(cell(1));
      assert.equal(await open(), "true");
      await click(p.locator(".show-source"));
      assert.equal(await p.locator(".requested dd").innerText(), "2027-01-20");
      await click(row.locator("input"));
      assert(await row.locator("input").isChecked());
      assert.equal(await open(), "true");
      await click(btn);
      assert.equal(await open(), "false");
      await click(cell(2), { position: { x: 3, y: 12 } });
      assert.equal(await open(), "true");
      await click(btn);
      await click(row.getByRole("button", { name: "編輯" }));
      assert.equal(await open(), "false");
      await click(p.getByText("取消", { exact: true }));
      await click(row.getByRole("button", { name: "複製" }));
      assert.equal(await open(), "false");
      await click(p.getByText("取消", { exact: true }));
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      await click(p.getByText("切換至原始 4 案例", { exact: true }));
      assert.deepEqual(await download(), require("./fixtures/scenarios.json")[0]);
      console.log("PASS");
    }
  } finally {
    await b.close();
  }
})();
