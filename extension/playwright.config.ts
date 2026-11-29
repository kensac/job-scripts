import { defineConfig } from "@playwright/test";

// Parallel worktrees each serve their own checkout, so the port is
// overridable; 8769 stays the default.
const port = Number(process.env.PREVIEW_PORT || 8769);

export default defineConfig({
  testDir: "./tests/browser",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE },
  },
  webServer: {
    command: `python3 -m http.server ${port} --bind 127.0.0.1 --directory ..`,
    url: `http://127.0.0.1:${port}/tests/extension/panel-preview.html`,
    reuseExistingServer: false,
  },
});
