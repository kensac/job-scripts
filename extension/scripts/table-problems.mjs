// The format check a form table must pass, for a tool outside the build
// (tools/publish_tables.py) that reads tables before publishing them. Reads
// the table files named on the command line and prints, as JSON, each one's
// problems as tableProblems in adapters/table-format.js finds them: the one
// definition of the format, the same check the build and the extension's
// published-table fetch run.
import { readFile } from "node:fs/promises";
import { tableProblems } from "../adapters/table-format.js";

const out = {};
for (const file of process.argv.slice(2)) {
  let table;
  try {
    table = JSON.parse(await readFile(file, "utf8"));
  } catch (e) {
    out[file] = [`not JSON: ${e.message}`];
    continue;
  }
  out[file] = tableProblems(table);
}
process.stdout.write(JSON.stringify(out) + "\n");
