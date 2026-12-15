# Project conventions

- Use `config.toml` as the default configuration filename.
- Use mise for environment and tooling management, and uv for the Python project.
- Prefer existing libraries over hand-rolled implementations, including typed TOML deserialization.
- Keep the recorder small and close to the existing Streamlink wait-and-record loop;
  a database is unnecessary for the basic recording workflow.
- Configure each Twitch channel with a display name, Twitch channel name, and timezone.
  Display names are restricted to `[A-Za-z0-9_]+` so filenames stay unambiguous.
- Use Streamlink to monitor and record video, and chat-downloader to record chat.
- Name completed video files `yyyy-mm-dd-n--name--streamlink.ts`, where `n` is
  the streamer's stream number for that day. Give chat files the same basename.
- Move completed video and chat recordings from `recording/` to `ready/`.
- Keep this file focused on useful project instructions; do not include private information.
- Source lives in the `src/recorder` package (uv_build backend, `recorder` console script),
  split in dependency order: `config` (typed TOML config) → `recording` (numbering, file
  pair moves, instance lock) → `streams` (Streamlink and chat-downloader subprocesses) →
  `monitor` (per-channel broadcast loop, concurrent run) → `cli` (Typer entry point).
- Keep inputs typed at the boundary: config validation lives in msgspec `Meta` constraints
  plus `__post_init__` for cross-field rules; CLI options come from Typer's typed signature;
  Streamlink's `--json` output decodes into msgspec structs.
- Broadcast IDs only decide whether a failed capture's retry appends to the same file.
  After a successful capture, the same ID returning live starts the next number:
  Streamlink 8.6 exits 0 on an implicit HLS end (no new segments before the queue
  deadline), not only on a real end, while read timeouts exit non-zero.
- Channel monitors are isolated: `monitor` logs `OSError`/`RuntimeError`/`ValueError`
  from live checks, capture setup, and moves, then retries; only cancellation ends it.
- `mise run test` runs unittest, Ruff lint, Ruff format check, and pyright; keep all four clean.
