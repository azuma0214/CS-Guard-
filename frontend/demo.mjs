import fs from "node:fs";
export const fixtures = Object.fromEntries(
  ["pass", "fail", "needs_review", "error", "scenarios"].map((k) => [
    k,
    JSON.parse(fs.readFileSync("fixtures/" + k + ".json", "utf8")),
  ]),
);
