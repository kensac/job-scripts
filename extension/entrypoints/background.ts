import { defineBackground } from "wxt/utils/define-background";
import { startBackground } from "../background/index.js";
import { ADAPTER_NAMES } from "../adapters/registry";

export default defineBackground(() => startBackground(ADAPTER_NAMES));
// Probe for CI scoping; this branch is never merged.
