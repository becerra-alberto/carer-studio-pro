/**
 * Playwright global teardown: stops the FastAPI server process and cleans up
 * the temp SQLite database file.
 */

import * as fs from "node:fs";
import * as path from "node:path";

const STATE_FILE = path.join(__dirname, ".test-state.json");

interface TestState {
  pid: number;
  tmpDbPath: string;
  port: number;
}

function killProcess(pid: number): void {
  try {
    process.kill(pid, "SIGTERM");
  } catch {
    // Process may already be gone.
    return;
  }

  // Wait up to 5 seconds for graceful exit, then SIGKILL.
  const deadline = Date.now() + 5_000;
  const poll = (): void => {
    while (Date.now() < deadline) {
      try {
        // Signal 0 checks if the process exists without sending a signal.
        process.kill(pid, 0);
      } catch {
        // Process has exited.
        return;
      }
      // Busy-wait in small increments (synchronous since this is teardown).
      const wait = 100;
      const end = Date.now() + wait;
      while (Date.now() < end) {
        /* spin */
      }
    }

    // Deadline exceeded — force kill.
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // Already dead.
    }
  };
  poll();
}

export default async function globalTeardown(): Promise<void> {
  if (!fs.existsSync(STATE_FILE)) {
    return;
  }

  const state: TestState = JSON.parse(fs.readFileSync(STATE_FILE, "utf-8"));

  // 1. Kill the server process.
  killProcess(state.pid);

  // 2. Delete the temp SQLite database.
  try {
    fs.unlinkSync(state.tmpDbPath);
  } catch {
    // File may not exist if setup failed partway.
  }

  // 3. Remove the state file.
  try {
    fs.unlinkSync(STATE_FILE);
  } catch {
    // Already gone.
  }
}
