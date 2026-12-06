import { defineBackground } from "wxt/utils/define-background";
import { startBackground } from "../background/index.js";
import { ADAPTER_NAMES } from "../adapters/registry";

// The instance a build was made for (JT_INSTANCE_URL, see wxt.config.ts), or
// "" for the build that works with any instance once connected.
declare const __JT_INSTANCE_URL__: string;

export default defineBackground(() => startBackground(ADAPTER_NAMES, __JT_INSTANCE_URL__));
