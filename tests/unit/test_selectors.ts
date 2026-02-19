/**
 * Unit tests for extension/src/selectors.ts and extension/manifest.json.
 *
 * Runs with: npx tsx tests/unit/test_selectors.ts
 */

import { readFileSync } from "fs";
import { resolve, dirname } from "path";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

import {
  JOB_TITLE,
  COMPANY_NAME,
  JOB_LOCATION,
  JD_BODY,
  SERVER_PORT,
  getServerUrl,
} from "../../extension/src/selectors.js";

let passed = 0;
let failed = 0;

function assert(condition: boolean, message: string): void {
  if (condition) {
    passed++;
    console.log(`  ✓ ${message}`);
  } else {
    failed++;
    console.error(`  ✗ ${message}`);
  }
}

// ---------------------------------------------------------------------------
// Selector constants
// ---------------------------------------------------------------------------

console.log("Selector constants:");

assert(
  typeof JOB_TITLE === "string" && JOB_TITLE.length > 0,
  "JOB_TITLE is a non-empty string"
);

assert(
  typeof COMPANY_NAME === "string" && COMPANY_NAME.length > 0,
  "COMPANY_NAME is a non-empty string"
);

assert(
  typeof JOB_LOCATION === "string" && JOB_LOCATION.length > 0,
  "JOB_LOCATION is a non-empty string"
);

assert(
  typeof JD_BODY === "string" && JD_BODY.length > 0,
  "JD_BODY is a non-empty string"
);

// ---------------------------------------------------------------------------
// Server configuration
// ---------------------------------------------------------------------------

console.log("\nServer configuration:");

assert(
  SERVER_PORT === 8099,
  "SERVER_PORT defaults to 8099"
);

assert(
  typeof SERVER_PORT === "number" && Number.isInteger(SERVER_PORT) && SERVER_PORT > 0,
  "SERVER_PORT is a positive integer"
);

assert(
  getServerUrl() === "http://localhost:8099",
  'getServerUrl() returns "http://localhost:8099" with default port'
);

assert(
  getServerUrl(3000) === "http://localhost:3000",
  "getServerUrl(3000) correctly interpolates custom port"
);

// ---------------------------------------------------------------------------
// manifest.json validation
// ---------------------------------------------------------------------------

console.log("\nmanifest.json:");

const manifestPath = resolve(__dirname, "../../extension/manifest.json");
const manifestRaw = readFileSync(manifestPath, "utf-8");
let manifest: Record<string, unknown>;

try {
  manifest = JSON.parse(manifestRaw);
  assert(true, "manifest.json is valid JSON");
} catch {
  assert(false, "manifest.json is valid JSON");
  process.exit(1);
}

assert(
  manifest.manifest_version === 3,
  "manifest_version is 3"
);

assert(
  Array.isArray(manifest.permissions) &&
    (manifest.permissions as string[]).includes("activeTab") &&
    (manifest.permissions as string[]).includes("scripting"),
  'permissions include "activeTab" and "scripting"'
);

assert(
  manifest.action !== undefined && typeof manifest.action === "object",
  "action field is present"
);

// ---------------------------------------------------------------------------
// Summary
// ---------------------------------------------------------------------------

console.log(`\n${passed} passed, ${failed} failed`);

if (failed > 0) {
  process.exit(1);
}
