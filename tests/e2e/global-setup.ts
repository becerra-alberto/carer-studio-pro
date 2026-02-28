/**
 * Playwright global setup: spawns the FastAPI server with an isolated temp
 * SQLite database and waits until the /status endpoint is healthy.
 */

import { spawn, type ChildProcess } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const TEST_PORT = parseInt(process.env.CAREER_TEST_PORT ?? "18099", 10);
const STATE_FILE = path.join(__dirname, ".test-state.json");
const HEALTH_URL = `http://localhost:${TEST_PORT}/status`;
const MAX_WAIT_MS = 15_000;

interface TestState {
  pid: number;
  tmpDbPath: string;
  port: number;
}

async function waitForHealth(url: string, timeoutMs: number): Promise<void> {
  const start = Date.now();
  let delay = 100;

  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.status === 200) return;
    } catch {
      // Server not ready yet — retry.
    }
    await new Promise((r) => setTimeout(r, delay));
    delay = Math.min(delay * 2, 2000);
  }

  throw new Error(
    `Server did not become healthy at ${url} within ${timeoutMs}ms`
  );
}

export default async function globalSetup(): Promise<void> {
  // 1. Create a temp SQLite database file.
  const tmpDbPath = path.join(
    os.tmpdir(),
    `carer-test-${Date.now()}-${Math.random().toString(36).slice(2)}.db`
  );
  // Touch the file so the path is valid.
  fs.writeFileSync(tmpDbPath, "");

  // 2. Spawn the FastAPI server as a child process.
  // Use venv python if available, fallback to system python3.
  const venvPython = path.resolve(__dirname, "../../.venv/bin/python3");
  const pythonBin = fs.existsSync(venvPython) ? venvPython : "python3";

  const serverProcess: ChildProcess = spawn(
    pythonBin,
    ["-m", "uvicorn", "server.main:app", "--host", "127.0.0.1", "--port", String(TEST_PORT)],
    {
      env: {
        ...process.env,
        CAREER_DB_PATH: tmpDbPath,
        CAREER_SERVER_PORT: String(TEST_PORT),
      },
      stdio: "pipe",
      detached: true,
    }
  );

  // Let the child run independently so teardown can find it by PID.
  serverProcess.unref();

  if (!serverProcess.pid) {
    throw new Error("Failed to spawn server process — no PID returned");
  }

  // 3. Write state file for teardown.
  const state: TestState = {
    pid: serverProcess.pid,
    tmpDbPath,
    port: TEST_PORT,
  };
  fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2));

  // 4. Poll /status with exponential backoff.
  await waitForHealth(HEALTH_URL, MAX_WAIT_MS);
}
