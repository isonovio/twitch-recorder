# Twitch recorder

## Config

- `config.toml`

```toml
[[channels]]
name = "Alice"
twitch_channel = "alice_twitch"
timezone = "America/New_York"
```

## Usage

```
uv run recorder --check
uv run recorder
```
