# Security Policy

## Project Status

This project is **archived and not actively maintained**. No security patches or updates will be issued.

## Do Not Use in Production

Career Studio Pro was built as a personal portfolio project and local-only tool. It was never designed for production deployment, multi-user environments, or handling sensitive data beyond the author's own career documents on a single machine.

## Reporting

If you discover a security issue in the code, you are welcome to open a GitHub issue for informational purposes. However, no fixes should be expected.

## Known Design Decisions

- All data stays local (SQLite on disk). No network calls except to the Claude CLI subprocess.
- The FastAPI server binds to `localhost` only. It is not intended to be exposed to a network.
- Career documents in `user_docs/` are gitignored and never committed.
