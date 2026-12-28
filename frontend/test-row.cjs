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
      console.log("PASS");
    }
  } finally {
    await b.close();
  }
})();
