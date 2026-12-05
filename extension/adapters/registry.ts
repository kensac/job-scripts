// Every reader this build carries, named as scripts/entrypoints.mjs names its
// content entry: the handwritten hosts plus one per recipe table. Read at
// build time from the same files, so a table added there is in this list
// without a second edit.
import hosts from "./hosts.json";

const recipeNames = import.meta.glob<string>("./recipes/*.json", { import: "name", eager: true });
// A form table's id and label only, not the table.
const tableSystems = import.meta.glob<string>("./tables/*.json", { import: "system", eager: true });
const tableLabels = import.meta.glob<string>("./tables/*.json", { import: "label", eager: true });

// Lowercased name to the name as written: the recipe's own casing
// ("SmartRecruiters"), a handwritten host capitalised ("Greenhouse").
export const ADAPTER_LABELS: Record<string, string> = Object.fromEntries([
  ...Object.keys(hosts).map((name) => [name, name.charAt(0).toUpperCase() + name.slice(1)]),
  ...Object.values(recipeNames).map((name) => [name.toLowerCase(), name]),
  ...Object.entries(tableSystems).map(([file, system]) => [system, tableLabels[file] ?? system]),
]);

export const ADAPTER_NAMES: readonly string[] = Object.keys(ADAPTER_LABELS).sort();
