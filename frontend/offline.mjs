import fs from "node:fs";
import { fixtures } from "./demo.mjs";
const html = fs.readFileSync("dist/index.html", "utf8");
const get = (x) => fs.readFileSync("dist" + x, "utf8");
const js = get(html.match(/src="([^"]+\.js)"/)[1]);
const css = get(html.match(/href="([^"]+\.css)"/)[1]);
fs.writeFileSync(
  "CS-Guard-Offline.html",
  html
    .replace(/<script.*?<\/script>/, "")
    .replace(/<link .*?>/, () => "<style>" + css + "</style>")
    .replace(
      "</html>",
      () =>
        "<script>window.offline=" +
        JSON.stringify(fixtures).replaceAll("<", "\\u003c") +
        '</script><script type="module">' +
        js.replace(/<\/script/gi, "<\\/script") +
        "</script></html>",
    ),
);
