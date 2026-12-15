# Twitch recorder

## Config

Copy `config.example.toml` to `config.toml` and edit it.

```toml
[[channels]]
url = "https://www.twitch.tv/alice_twitch"

[[channels]]
url = "https://www.youtube.com/@SomeHandle"  # name and timezone are optional
name = "Some"
timezone = "America/New_York"
```

## Usage

```
uv run recorder --config config.toml --check
uv run recorder --config config.toml
```
