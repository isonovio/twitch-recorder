from recorder.platforms import twitch, youtube
from recorder.platforms.platform import Platform


def detect(url: str) -> Platform:
    for platform in (twitch.PLATFORM, youtube.PLATFORM):
        if platform.matches(url):
            return platform
    raise ValueError(f"Unsupported channel URL: {url}")
