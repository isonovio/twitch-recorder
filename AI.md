# Twitch recorder

Small Python program that watches Twitch and YouTube channels and archives each broadcast's video,
plus chat on Twitch, as matching files. Runs on macOS/Linux. Keep this file a description of the current state
with no private information; rewrite affected sections when the code changes.

## Getting started

- Tooling: mise pins Python and uv (`mise.toml`); uv manages dependencies (`pyproject.toml`, `uv.lock`).
- `mise trust && mise install`, then `uv sync`.
- `mise run test`: unittest, Ruff lint, Ruff format check, pyright. Keep all four clean.
- `cp config.example.toml config.toml` (gitignored), then `uv run recorder --config config.toml --check`
  validates it and `uv run recorder --config config.toml` records. `--config` is required;
  `python -m recorder` also works.

## Requirements

- Channels are configured in a TOML file passed with `--config` as `[[channels]]` with
  `url` (required: `https://www.twitch.tv/<login>` or `https://www.youtube.com/@<handle>`), `name`
  (optional, defaults to the login/handle mapped to `[A-Za-z0-9_]+`), and `timezone` (optional IANA
  name, default `UTC`). Top-level options: `data_dir` (relative to the
  config file), `poll_seconds` (30), `retry_seconds` (15), `quality` ("best").
- Streamlink monitors and records video; chat-downloader records chat.
- Completed files: `yyyy-mm-dd-n--name--streamlink.ts` plus the same basename with `.jsonl` for chat.
  The date is the channel's timezone at capture start; `n` starts at 1 per name per day.
- Capture into `<data_dir>/recording/`, move completed pairs to `<data_dir>/ready/`.
- Prefer existing libraries over hand-rolled code; keep the design simple. No database.

## Layout

`src/recorder` package (uv_build backend, `recorder` console script), in dependency order:

- `config`: frozen `Channel`/`Config` dataclasses decoded by `msgspec.toml.decode(..., type=Config)`.
  Field rules are msgspec `Meta` constraints (explicit name `[A-Za-z0-9_]+`, positive intervals,
  non-empty channels/quality). `Channel.__post_init__` checks the timezone, that `detect(url)` finds a
  platform, and that a default name can be derived; `Channel.platform` and `Channel.label` (name or
  default) are `cached_property`s, evaluated once in `__post_init__` to validate early. `Config.__post_init__` requires unique labels and URLs.
- `recording`: `Recording(root, stem, broadcast_id, kinds)` owns the data-dir layout; `video` is a
  path in `recording/`, `chat` too or `None` when the platform has no chat source (`kinds` is video, plus
  chat when `channel.platform.chat` exists; the file loops iterate over it). `start` takes the channel-local day and the next number (highest
  match in `recording/` and `ready/`, plus one) and reserves the files by touching them; `finish`
  refuses to overwrite, then moves them to `ready/`. `instance_lock` is an `fcntl` lock on
  `<data_dir>/.recorder.lock`.
- `client`: external CLIs, knowing nothing of channels or config.
  - `process`: spawns subprocesses in their own session; `stop` sends SIGINT, then kills after 10 s
    (also on cancellation). `run` returns the exit code; `output` returns stdout or raises `RuntimeError`.
  - `streamlink`: `wait_for_live` (`--retry-streams`, `--retry-max=0 --json`, broadcast ID decoded
    into msgspec structs) and `record` (append `--stdout` to a file, optional `--hls-live-restart`).
  - `chat_downloader`: `record` runs the native JSONL writer until it exits.
- `platforms`: one module per site, like `client`; used by `config` and `streams`.
  - `platform`: `Platform(pattern, stream_url_template, stream, chat)`. `stream: StreamSource` is a
    protocol (`wait_for_live`, `record`) satisfied by the `client.streamlink` module;
    `chat: ChatSource | None` is `(url, broadcast_id, path) -> exit code`, or `None` for video only. `default_name` maps the
    URL's `name` group to `[A-Za-z0-9_]+` or asks for an explicit name.
  - `twitch` / `youtube`: each exports `PLATFORM`, accepting only canonical channel URLs
    (`https://www.twitch.tv/<login>`, `https://www.youtube.com/@<handle>`). YouTube streams from
    `@<handle>/live` (so Streamlink picks the current live video, not a channel-page VOD); it has no
    chat source (see External API evidence).
  - `__init__`: `detect(url)` returns the matching platform or raises `ValueError`.
- `streams`: thin wrappers mapping `Channel`/`Config`/`Recording` onto `channel.platform`: the stream
  source gets `Channel.stream_url` (cached; e.g. YouTube's `/live` URL), the chat source gets the
  channel URL and the recording's broadcast ID. `_record_chat` restarts chat after `retry_seconds`; `capture` runs video and chat together and stops chat when
  video ends, or records video alone when the platform has no chat source.
- `monitor`: per-channel loop, logging `Monitoring <label> at <url>` at startup and holding the unfinished `Recording`; `run` starts one per channel in a
  `TaskGroup` and cancels its own task on SIGINT/SIGTERM, which cancels every channel.
- `cli`: Typer command with typed options.
- `tests/test_recorder.py`: simulated broadcasts and processes; no Twitch access needed.

## Behavior and invariants

- The unfinished `Recording`'s broadcast ID only decides whether a retry appends to the same
  pair. `--hls-live-restart` is used only while the video file is empty (first attempt).
- After a successful capture, the same ID returning live starts the next number.
- Shutdown leaves partial pairs in `recording/`; a restart starts a new number with no broadcast
  recovery. A failed capture followed by a different broadcast also stays in `recording/`.
- Each channel logs and retries its own `OSError`/`RuntimeError`/`ValueError` after `retry_seconds`;
  only cancellation ends a monitor. A failed move leaves its pair in `recording/`; if the same
  broadcast returns live, it appends to that pair.
- The two moves in `finish` are separate; an interruption between them leaves one file behind.
- Today's files must stay in `recording/` or `ready/` to keep numbering correct.
- Streamlink runs with `--no-config` and public access; config changes need a restart.

## Deployment

- Docker image: single stage on `ghcr.io/astral-sh/uv:<uv>-python3.13-trixie-slim` (uv version matches
  `mise.toml`). `uv sync --frozen --no-dev` at build time; the entry point is
  `uv run --project=/app --no-sync recorder` in `/recorder`. `--no-sync` keeps uv from touching the
  root-owned `/app` when running as a non-root UID; uv forwards SIGTERM to the recorder.
  `HOME=/tmp` keeps Streamlink/chat-downloader caches writable.
- `.dockerignore` allowlists `pyproject.toml`, `uv.lock`, and `src/`, so configs and recordings never
  enter the image.
- CI (`.github/workflows/image.yml`): on push to `main` (or manual dispatch), `test` runs
  `mise run test` via mise-action; `image` then builds and pushes
  `ghcr.io/<owner>/twitch-recorder` tagged `latest` and `sha-<short>`, authenticating with the
  workflow's `GITHUB_TOKEN` (`packages: write`).
- The repo and the GHCR image are public, so the server pulls without `docker login`. Package
  visibility is set separately from the repo (package settings on GitHub).
- Server update: `docker compose pull && docker compose up -d` in the server folder.
- `deploy/compose.yaml` is the server-side file: the server folder holds only `compose.yaml`,
  `config.toml`, and the data directory (`data_dir`, e.g. `data/`), mounted at `/recorder`; compose
  passes `--config config.toml`.
  `init: true` and `stop_grace_period: 60s` let SIGTERM stop the child processes cleanly;
  `user: 1000:1000` keeps files owned by the server user.

## External API evidence (Streamlink 8.6.1, chat-downloader 0.2.8)

- Streamlink `--json` without a stream name prints `{"metadata": {"id": ...}}`; the Twitch plugin
  fills `id` from the GQL stream ID. `--retry-max 0` retries forever.
- Streamlink exits 0 on an explicit `ENDLIST` or an implicit HLS end (no new segments before the
  queue deadline, e.g. a streamer reconnect); a read timeout exits non-zero.
- chat-downloader `--overwrite=false` appends to an existing file; SIGINT closes the writer cleanly.
- Streamlink resolves `https://www.youtube.com/@<handle>/live` to the current live video and reports its
  video ID as `metadata.id` (checked against a 24/7 channel).
- chat-downloader 0.2.8 (latest; last push Nov 2025) fails on YouTube with "Unable to parse initial
  video data" and still exits 0; upstream issues are open. YouTube's `chat` is therefore `None`
  (video only). To re-enable once fixed, give `youtube.PLATFORM` a chat source that runs
  chat-downloader on `https://www.youtube.com/watch?v=<broadcast_id>`.
- YouTube may serve datacenter IPs a "confirm you're not a bot" page (seen on the VPS). Streamlink then
  reports no playable streams, so the channel looks offline and keeps waiting without an error. The
  same URL works from a residential connection.
- Both CLIs accept `--option=value`.

## Conventions

- Ruff: line length 120, `skip-magic-trailing-comma`; shorten long calls with constants/helpers
  rather than `# fmt: skip`.
- Inputs are typed at boundaries: msgspec for config and Streamlink JSON, Typer for CLI options.
- Pyright runs in strict mode; module-internal names carry a leading underscore.
- Keep README minimal (config example and usage).

## Status

- The Docker image runs on the VPS. A full live Twitch broadcast landing in `ready/` has not been
  explicitly confirmed.
- Open: YouTube recording does not work from the VPS because of the bot check above. Options, none
  tried or implemented:
  1. Cookies (try first): test Streamlink on the VPS with `--http-cookies-file`, exported from a
     throwaway Google account. If it works, add an optional per-channel `cookies_file` (relative to
     the config file) passed to Streamlink. Keep cookies on the server only, never in git.
  2. A residential proxy via `--http-proxy`.
  3. Record YouTube channels from a home machine.
