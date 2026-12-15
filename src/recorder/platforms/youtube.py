import re

from recorder.client import streamlink
from recorder.platforms.platform import Platform

PLATFORM = Platform(
    pattern=re.compile(r"https://www\.youtube\.com/@(?P<name>[\w.-]+)"),
    stream_url_template="https://www.youtube.com/@{name}/live",
    stream=streamlink,
    chat=None,
)
