// Every reader this build carries, named as scripts/entrypoints.mjs names its
// content entry: the handwritten hosts plus one per recipe table. Read at
// build time from the same files, so a recipe added there is in this list
// without a second edit. Only each table's `name` is bundled, not the table.
import hosts from "./hosts.json";

const recipeNames = import.meta.glob<string>("./recipes/*.json", { import: "name", eager: true });

// Lowercased name to the name as written: the recipe's own casing
// ("SmartRecruiters"), a handwritten host capitalised ("Greenhouse").
export const ADAPTER_LABELS: Record<string, string> = Object.fromEntries([
  ...Object.keys(hosts).map((name) => [name, name.charAt(0).toUpperCase() + name.slice(1)]),
  ...Object.values(recipeNames).map((name) => [name.toLowerCase(), name]),
]);

export const ADAPTER_NAMES: readonly string[] = Object.keys(ADAPTER_LABELS).sort();
