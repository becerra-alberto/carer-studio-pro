import { defineConfig } from "@playwright/test";
import * as path from "node:path";

const TEST_PORT = parseInt(process.env.CAREER_TEST_PORT ?? "18099", 10);
const HEADED = process.env.HEADED === "1";

export default defineConfig({
  testDir: ".",
  globalSetup: path.resolve(__dirname, "global-setup.ts"),
  globalTeardown: path.resolve(__dirname, "global-teardown.ts"),

  timeout: 30_000,
  globalTimeout: 60_000,

  workers: 1,

  use: {
    baseURL: `http://localhost:${TEST_PORT}`,
    headless: !HEADED,
  },

  projects: [
    {
      name: "chromium",
      use: {
        browserName: "chromium",
        launchOptions: {
          args: [
            `--disable-extensions-except=${path.resolve(__dirname, "../../extension")}`,
            `--load-extension=${path.resolve(__dirname, "../../extension")}`,
          ],
          headless: !HEADED,
        },
      },
    },
  ],
});
