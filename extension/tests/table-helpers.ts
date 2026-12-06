import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { FormField } from "../adapters/types";

export const root = fileURLToPath(new URL("../", import.meta.url));
export const tableFiles = readdirSync(path.join(root, "adapters/tables")).filter(f => f.endsWith(".json"));
export const table = (system: string) => JSON.parse(readFileSync(path.join(root, "adapters/tables", `${system}.json`), "utf8"));
export const fixture = (name: string) => readFileSync(path.join(root, "tests/fixtures", name), "utf8");
export const byLabel = (fields: FormField[], start: string) => fields.find(f => f.label.startsWith(start))!;
