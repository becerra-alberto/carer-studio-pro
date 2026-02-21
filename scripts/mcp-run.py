#!/usr/bin/env python3
import argparse, json, os, sys, hashlib, time, subprocess, socket
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import urlopen, Request

def sh(cmd):
    return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()

def git_root():
    try:
        return sh(["git", "rev-parse", "--show-toplevel"])
    except Exception:
        return str(Path.cwd())

def git_branch():
    try:
        b = sh(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        return b if b else "detached"
    except Exception:
        return "unknown"

def stable_hash(s: str, n=8) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:n]

def now_utc_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

def ensure_abs(p: str) -> str:
    return str(Path(p).expanduser().resolve())

def default_registry(repo_root: str) -> Path:
    return Path(repo_root) / ".mcp" / "registry"

def port_from_namespace(base: int, span: int, ns: str) -> int:
    h = int(hashlib.sha256(ns.encode("utf-8")).hexdigest()[:8], 16)
    return base + (h % span)

def http_json(url: str, timeout_s: float = 2.0):
    req = Request(url, headers={"Accept": "application/json"})
    with urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))

def read_devtools_ws_from_user_data_dir(user_data_dir: str, timeout_s: float = 10.0):
    """
    Chrome/Chromium with --remote-debugging-port=0 writes a file:
      <user-data-dir>/DevToolsActivePort
    First line: port
    Then we can GET http://127.0.0.1:<port>/json/version to retrieve webSocketDebuggerUrl.
    """
    ud = Path(user_data_dir)
    f = ud / "DevToolsActivePort"
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if f.exists():
            try:
                lines = f.read_text().splitlines()
                port = int(lines[0].strip())
                v = http_json(f"http://127.0.0.1:{port}/json/version", timeout_s=2.0)
                ws = v.get("webSocketDebuggerUrl")
                if ws:
                    return port, ws
            except Exception:
                pass
        time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for DevToolsActivePort / ws endpoint in {user_data_dir}")

def get_playwright_chromium_executable():
    """
    We use Playwright only to locate its bundled Chromium executable.
    This avoids depending on Google Chrome.app (and avoids extension-flag removals in newer branded Chrome).
    """
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            # BrowserType has executable_path in Playwright Python.
            return p.chromium.executable_path
    except Exception as e:
        raise RuntimeError(
            "Playwright is required for Step 2. Install with:\n"
            "  python3 -m pip install playwright\n"
            "  python3 -m playwright install chromium\n"
            f"Underlying error: {e}"
        )

def cmd_launch(args):
    repo = git_root()
    branch = git_branch()
    repo_name = Path(repo).name

    agent = args.agent
    mode = args.mode
    profile_kind = args.profile

    # deterministic namespace for stable resources
    ns_base = f"{repo}|{branch}|{agent}|{mode}|{profile_kind}"
    ns = stable_hash(ns_base, 12)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{ts}_{ns}_{stable_hash(str(time.time()), 6)}"

    reg = default_registry(repo)
    run_dir = reg / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    if profile_kind == "persistent":
        user_data_dir = ensure_abs(str(Path(repo) / ".mcp" / "profiles" / f"{branch}_{agent}_{mode}_{ns}"))
    else:
        user_data_dir = ensure_abs(str(Path(repo) / ".mcp" / "profiles" / "ephemeral" / run_id))
    Path(user_data_dir).mkdir(parents=True, exist_ok=True)

    logs_dir = ensure_abs(str(run_dir / "logs"))
    Path(logs_dir).mkdir(parents=True, exist_ok=True)

    ext_path = ensure_abs(args.ext) if args.ext else None
    if mode == "extension" and not ext_path:
        print("ERROR: --mode extension requires --ext <folder containing manifest.json>", file=sys.stderr)
        sys.exit(2)
    if ext_path:
        manifest = Path(ext_path) / "manifest.json"
        if not manifest.exists():
            print(f"ERROR: extension path does not contain manifest.json: {manifest}", file=sys.stderr)
            sys.exit(2)

    # reserve deterministic app ports now (even if unused yet)
    frontend_port = port_from_namespace(3000, 2000, ns)
    backend_port = port_from_namespace(8000, 2000, ns)

    session = {
        "run_id": run_id,
        "repo": repo_name,
        "repo_root": ensure_abs(repo),
        "branch": branch,
        "agent": agent,
        "mode": mode,  # web|extension
        "profile": profile_kind,  # persistent|ephemeral
        "browser": {
            "engine": None,
            "persistent": (profile_kind == "persistent" or mode == "extension"),
            "user_data_dir": user_data_dir,
            "pid": None,
            "cdp_port": None,
            "cdp_ws_endpoint": None,
        },
        "extension": {
            "path": ext_path,
            "loaded": False,
            "id": None,
        },
        "app_ports": {
            "frontend": frontend_port,
            "backend": backend_port,
        },
        "logs": {
            "dir": logs_dir,
            "launcher": ensure_abs(str(run_dir / "launcher.log")),
            "playwright": ensure_abs(str(run_dir / "playwright.log")),
            "console": ensure_abs(str(run_dir / "console.log")),
        },
        "status": "provisioned",
        "started_at": now_utc_iso(),
    }

    session_path = run_dir / "session.json"
    session_path.write_text(json.dumps(session, indent=2))

    # ---- STEP 2: Actually launch browser (detached), discover CDP endpoint ----
    exe = get_playwright_chromium_executable()

    chrome_args = [
        exe,
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-sync",
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
        "about:blank",
    ]

    # Extension loading flags (works in Playwright Chromium)
    if mode == "extension" and ext_path:
        chrome_args.extend([
            f"--disable-extensions-except={ext_path}",
            f"--load-extension={ext_path}",
        ])

    # Launch detached so script can exit while browser keeps running
    launcher_log = open(session["logs"]["launcher"], "a", buffering=1)
    launcher_log.write(f"[{now_utc_iso()}] Launch cmd:\n  " + " ".join(chrome_args) + "\n")

    proc = subprocess.Popen(
        chrome_args,
        stdout=launcher_log,
        stderr=launcher_log,
        start_new_session=True,  # detach from this terminal/session
    )

    # Discover ws endpoint
    try:
        cdp_port, ws = read_devtools_ws_from_user_data_dir(user_data_dir, timeout_s=15.0)
        session["browser"]["engine"] = "playwright-chromium-subprocess"
        session["browser"]["pid"] = proc.pid
        session["browser"]["cdp_port"] = cdp_port
        session["browser"]["cdp_ws_endpoint"] = ws
        session["status"] = "running"
        if mode == "extension" and ext_path:
            # We set to True once browser is up with flags; Step 3 can verify via targets/UI.
            session["extension"]["loaded"] = True
        session_path.write_text(json.dumps(session, indent=2))
    except Exception as e:
        session["browser"]["engine"] = "playwright-chromium-subprocess"
        session["browser"]["pid"] = proc.pid
        session["status"] = "error"
        session["error"] = str(e)
        session_path.write_text(json.dumps(session, indent=2))
        raise

    # Update index
    index_path = reg / "index.json"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index = []
    if index_path.exists():
        try:
            index = json.loads(index_path.read_text())
        except Exception:
            index = []
    index = [x for x in index if x.get("run_id") != run_id]
    index.append({"run_id": run_id, "status": session["status"], "mode": mode, "agent": agent, "started_at": session["started_at"]})
    index_path.write_text(json.dumps(index, indent=2))

    print(str(session_path))

def cmd_status(args):
    repo = git_root()
    reg = default_registry(repo)
    index_path = reg / "index.json"
    if not index_path.exists():
        print("No runs found.")
        return
    index = json.loads(index_path.read_text())
    for item in sorted(index, key=lambda x: x.get("started_at", ""), reverse=True):
        print(f'{item["run_id"]}  {item.get("status")}  mode={item.get("mode")}  agent={item.get("agent")}  started={item.get("started_at")}')

def main():
    p = argparse.ArgumentParser(prog="mcp-run")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("launch", help="Provision run + launch browser (Step 2).")
    pl.add_argument("--agent", required=True, choices=["claude", "codex", "manual"])
    pl.add_argument("--mode", required=True, choices=["web", "extension"])
    pl.add_argument("--profile", default="persistent", choices=["persistent", "ephemeral"])
    pl.add_argument("--ext", help="Path to unpacked extension folder containing manifest.json (required for mode=extension)")
    pl.set_defaults(func=cmd_launch)

    ps = sub.add_parser("status", help="List known runs.")
    ps.set_defaults(func=cmd_status)

    args = p.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
