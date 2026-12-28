const assert = require("node:assert/strict");
(async () => {
  const b = await require("playwright").chromium.launch({ channel: "chrome" });
  try {
    const p = await b.newPage({
        viewport: { width: 1440, height: 930 },
        deviceScaleFactor: 0.55,
      }),
      errors = [];
    p.on("pageerror", (e) => errors.push(e));
    p.on("request", (r) => {
      if (r.url().startsWith("http")) errors.push(r.url());
    });
    p.setDefaultTimeout(19000);
    const click = (x) => p.getByText(x, { exact: true }).first().click(),
      fit = async () => {
        for (const width of [375, 768, 1440]) {
          await p.setViewportSize({ width, height: 930 });
          assert.equal(
            await p.evaluate(() => document.documentElement.scrollWidth),
            width,
          );
        }
      },
      shot = async (x) => {
        if (process.env.CAPTURE)
          await p.screenshot({ path: "../" + x + ".png" });
      };
    await p.goto(
      require("url").pathToFileURL(
        require("path").resolve("CS-Guard-Offline.html"),
      ).href,
    );
    await p.locator(".batch table").waitFor();
    await fit();
    await p.locator(".batch table .link").first().click();
    await p.locator(".show-source").first().click();
    assert.equal(await p.locator(".requested dd").innerText(), "2027-01-20");
    await fit();
    await click("下一頁");
    await click("全選篩選結果");
    await click("設定測試（30）");
    await fit();
    await click("開始模擬測試");
    await fit();
    await shot("exec");
    await p.locator(".bar").first().waitFor();
    await fit();
    await p.locator(".batch > details summary").first().click();
    await fit();
    assert.equal(await p.locator(".explain .facts").count(), 30);
    assert.equal(await p.locator(".explain .check").count(), 30);
    assert.equal(await p.locator(".explain .finding").count(), 12);
    assert.equal(await p.locator(".explain .suggest").count(), 10);
    await p.locator("details[open] .show-source").click();
    const card = p.locator(".batch > details").first();
    for (const s of [
      "ORD-1001",
      "2027-01-12",
      "2027-01-20",
      "SHIP-3.2",
      "建議回覆",
    ])
      assert((await card.innerText()).includes(s));
    if (process.env.CAPTURE) await card.screenshot({ path: "../review.png" });
    console.log(await p.locator(".metrics").innerText());
    assert.equal(await p.locator(".batch > details").count(), 30);
    await p.locator(".bar").first().click();
    assert.equal(await p.locator(".batch > details").count(), 3);
    await click("考題管理");
    await click("清除勾選");
    await click("上一頁");
    await p.getByLabel("SC-001", { exact: true }).check();
    await click("設定測試（1）");
    await click("開始模擬測試");
    await p.locator(".bar").first().waitFor();
    assert.equal(await p.locator(".batch > details").count(), 1);
    await click("歷史紀錄");
    assert.equal(await p.locator(".entry").count(), 2);
    assert.deepEqual(errors, []);
    console.log("Batch PASS");
  } finally {
    await b.close();
  }
})();
