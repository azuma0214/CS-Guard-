const assert = require("node:assert/strict");
(async () => {
  const b = await require("playwright").chromium.launch({ channel: "chrome" });
  try {
    for (const width of [375, 1440])
      for (const legacy of [false, true]) {
        const p = await b.newPage({ viewport: { width, height: 900 } });
        p.setDefaultTimeout(4500);
        const click = (x) => p.getByText(x, { exact: true }).first().click();
        await p.goto(
          require("url").pathToFileURL(
            require("path").resolve("CS-Guard-Offline.html"),
          ).href,
        );
        await p.evaluate((legacy) => {
          const { report, detail } = window.offline.fail;
          if (legacy) {
            detail.context = null;
            delete report.citation_counts;
          } else {
            detail.verdict.citations.push({ type: "response_rule", ref: "E2.必含" });
            report.citation_counts.response_rule++;
          }
        }, legacy);
        await click("切換至原始 4 案例");
        await click("風險報告");
        await p
          .locator("button")
          .filter({ hasText: "DEMO-002" })
          .first()
          .click();
        for (const label of legacy
          ? ["此報告未提供引用統計"]
          : ["政策條文 1 筆", "訂單欄位 1 筆", "應對規範 1 筆"])
          await p.getByText(label, { exact: true }).first().waitFor();
        const summary = p
          .locator("summary")
          .filter({ hasText: "SC-001" })
          .first();
        await summary.click();
        const panel = p.locator("details[open] .snapshot").first();
        await panel.waitFor();
        if (legacy) assert.equal(await panel.innerText(), "無歷史資料");
        else {
          assert.equal(await panel.locator(".used-policy .clause").count(), 1);
          assert.equal(await panel.locator(".other-policy .clause").count(), 4);
          const other = panel.locator(".other-policy"),
            first = other.locator(".clause").first();
          assert(await panel.locator(".used-policy .clause").isVisible());
          assert(!(await first.isVisible()));
          assert(
            !(await panel.innerText()).includes("customer_requested_ship_date"),
          );
          const refs = await panel.locator(".ref-list").innerText();
          assert(refs.includes("應對規範") && refs.includes("E2.必含"));
          for (const part of [
            "訂單依據",
            "ORD-1001",
            "客戶指定出貨日",
            "2027-01-20",
            "政策依據",
            "SHIP-3.2",
            "指定出貨日",
          ])
            assert(refs.includes(part));
          await other.locator("summary").click();
          assert(await first.isVisible());
          await other.locator("summary").click();
          assert(!(await first.isVisible()));
          assert(
            (await panel.locator(".used-policy").innerText()).includes(
              "SHIP-3.2",
            ),
          );
          for (const s of [
            "2027-01-12",
            "2027-01-20",
            "2027-01-05T10:00:00+08:00",
            "非休息日",
          ])
            assert((await panel.innerText()).includes(s));
        }
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
        console.log("PR 41 PASS, legacy:", legacy);
      }
  } finally {
    await b.close();
  }
})();
