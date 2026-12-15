# Twitch recorder

## Config

Copy `config.example.toml` to `config.toml` and edit it.

```toml
[[channels]]
name = "Alice"
twitch_channel = "alice_twitch"
timezone = "America/New_York"
```

## Usage

```
uv run recorder --config config.toml --check
uv run recorder --config config.toml
```
