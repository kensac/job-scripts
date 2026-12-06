// Every reader this build carries, named as scripts/entrypoints.mjs names its
// content entry: the handwritten hosts plus one per form table. Read at
// build time from the same files, so a table added there is in this list
// without a second edit.
import hosts from "./hosts.json";

// A form table's id and label only, not the table.
const tableSystems = import.meta.glob<string>("./tables/*.json", { import: "system", eager: true });
const tableLabels = import.meta.glob<string>("./tables/*.json", { import: "label", eager: true });

// Adapter id to the name a person reads: a table's label
// ("SmartRecruiters"), a handwritten host capitalised ("Greenhouse").
export const ADAPTER_LABELS: Record<string, string> = Object.fromEntries([
  ...Object.keys(hosts).map((name) => [name, name.charAt(0).toUpperCase() + name.slice(1)]),
  ...Object.entries(tableSystems).map(([file, system]) => [system, tableLabels[file] ?? system]),
]);

export const ADAPTER_NAMES: readonly string[] = Object.keys(ADAPTER_LABELS).sort();
