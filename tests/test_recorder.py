import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from recorder.config import Channel, Config, load_config
from recorder.monitor import monitor
from recorder.platforms import detect
from recorder.recording import Recording, instance_lock
from recorder.streams import capture, wait_for_live


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.channel = Channel("https://www.twitch.tv/alice", "Alice_test", "America/New_York")
        self.now = datetime(2026, 10, 6, 2, tzinfo=UTC)

    def test_timezone_numbering_from_both_directories(self):
        first = Recording.start(self.root, self.channel, "b", self.now)
        self.assertEqual(first.video.name, "2026-10-05-1--Alice_test--streamlink.ts")
        first.finish()
        second = Recording.start(self.root, self.channel, "b", self.now)
        self.assertEqual(second.video.name, "2026-10-05-2--Alice_test--streamlink.ts")
        third = Recording.start(self.root, self.channel, "b", self.now)
        self.assertEqual(third.video.name, "2026-10-05-3--Alice_test--streamlink.ts")
        assert third.chat
        self.assertEqual(third.chat.name, "2026-10-05-3--Alice_test--streamlink.jsonl")
        tomorrow = datetime(2026, 10, 6, 12, tzinfo=UTC)
        next_day = Recording.start(self.root, self.channel, "b", tomorrow)
        self.assertEqual(next_day.video.name, "2026-10-06-1--Alice_test--streamlink.ts")

    def test_counter_uses_maximum_and_chat_only_reservation(self):
        directory = self.root / "ready"
        directory.mkdir()
        (directory / "2026-10-05-7--Alice_test--streamlink.jsonl").touch()
        (directory / "2026-10-05-999--Alice--streamlink.ts").touch()
        result = Recording.start(self.root, self.channel, "b", self.now)
        self.assertEqual(result.video.name, "2026-10-05-8--Alice_test--streamlink.ts")

    def test_never_overwrites_ready_pair(self):
        recording = Recording.start(self.root, self.channel, "b", self.now)
        assert recording.chat
        (self.root / "ready" / recording.chat.name).write_text("existing")
        with self.assertRaises(FileExistsError):
            recording.finish()
        self.assertTrue(recording.video.exists())
        self.assertTrue(recording.chat.exists())

    def test_video_only_platform(self):
        recording = Recording.start(self.root, Channel("https://www.youtube.com/@alice"), "b", self.now)
        self.assertIsNone(recording.chat)
        self.assertEqual([path.name for path in (self.root / "recording").iterdir()], [recording.video.name])
        recording.finish()
        self.assertEqual([path.name for path in (self.root / "ready").iterdir()], [recording.video.name])

    def test_instance_lock(self):
        with instance_lock(self.root), self.assertRaises(RuntimeError):
            with instance_lock(self.root):
                pass
        with instance_lock(self.root):
            pass


class ConfigTests(unittest.TestCase):
    def test_typed_toml_and_relative_data_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('data_dir="captures"\n[[channels]]\nurl="https://www.youtube.com/@Some.Handle"\n')
            config = load_config(path)
            self.assertIsInstance(config, Config)
            self.assertIsInstance(config.channels[0], Channel)
            self.assertEqual(config.root, Path(directory).resolve() / "captures")
            self.assertEqual(config.poll_seconds, 30)
            self.assertEqual(config.channels[0].label, "Some_Handle")
            self.assertEqual(config.channels[0].timezone, "UTC")

    def test_invalid_field_type_and_domain_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            entry = '[[channels]]\nname="Alice"\nurl="https://www.twitch.tv/alice"\ntimezone="UTC"\n'
            for text in (
                'poll_seconds="fast"\n' + entry,
                "poll_seconds=0\n" + entry,
                entry.replace('name="Alice"', "name=123"),
                entry.replace('name="Alice"', 'name="../Alice"'),
                entry.replace('timezone="UTC"', 'timezone="Nowhere/City"'),
                'quality=""\n' + entry,
                "channels=[]\n",
                entry + entry,
                entry + entry.replace('name="Alice"', 'name="Bob"'),
                entry + entry.replace("twitch.tv/alice", "twitch.tv/bob"),
                entry.replace("https://www.twitch.tv/alice", "https://example.com/alice"),
                '[[channels]]\nurl="https://www.youtube.com/@日本"\n',
            ):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    load_config(path)


class PlatformTests(unittest.IsolatedAsyncioTestCase):
    def test_twitch_channel(self):
        url = "https://www.twitch.tv/alice_twitch"
        self.assertEqual(detect(url).stream_url(url), url)
        self.assertEqual(detect(url).default_name(url), "alice_twitch")

    def test_youtube_channel_resolves_to_live(self):
        url = "https://www.youtube.com/@Some.Handle-x"
        self.assertEqual(detect(url).stream_url(url), f"{url}/live")
        self.assertEqual(detect(url).default_name(url), "Some_Handle_x")

    def test_unusable_default_name_and_unsupported_urls(self):
        with self.assertRaises(ValueError):
            detect("https://www.youtube.com/@日本").default_name("https://www.youtube.com/@日本")
        for url in (
            "https://example.com/alice",
            "https://twitch.tv/alice",
            "https://www.twitch.tv/alice/",
            "https://www.youtube.com/@alice/live",
            "https://www.youtube.com/channel/UC0123456789abcdefghijkl",
            "https://www.youtube.com/watch?v=abcdefghijk",
        ):
            with self.assertRaises(ValueError):
                detect(url)

    async def test_chat_sources(self):
        self.assertIsNone(detect("https://www.youtube.com/@alice").chat)
        chat = detect("https://www.twitch.tv/alice").chat
        assert chat
        process = AsyncMock()
        process.returncode = 0
        process.wait.return_value = 0
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
            self.assertEqual(await chat("https://www.twitch.tv/alice", "b", Path("chat.jsonl")), 0)
        self.assertIn("https://www.twitch.tv/alice", spawn.call_args.args)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_appends_and_finished_broadcast_restarts_numbered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
            config = Config([channel], str(root), poll_seconds=0.001, retry_seconds=0.001)
            captured: list[Recording] = []

            async def fake_capture(channel: Channel, config: Config, recording: Recording) -> int:
                captured.append(recording)
                with recording.video.open("ab") as file:
                    file.write(b"ts-data")
                return 1 if len(captured) == 1 else 0

            wait = AsyncMock(
                side_effect=["one", RuntimeError("network failure"), "one", "one", "two", asyncio.CancelledError]
            )
            with patch("recorder.monitor.wait_for_live", wait), patch("recorder.monitor.capture", fake_capture):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(len(captured), 4)
            self.assertEqual(captured[0], captured[1])
            self.assertEqual(len(set(captured[1:])), 3)
            self.assertEqual(len(list((root / "ready").iterdir())), 6)
            self.assertEqual(list((root / "recording").iterdir()), [])
            self.assertEqual((root / "ready" / captured[0].video.name).read_bytes(), b"ts-datats-data")

    async def test_shutdown_leaves_partial_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
            config = Config([channel], str(root))
            with (
                patch("recorder.monitor.wait_for_live", AsyncMock(return_value="one")),
                patch("recorder.monitor.capture", AsyncMock(side_effect=asyncio.CancelledError)),
            ):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(len(list((root / "recording").iterdir())), 2)
            self.assertEqual(list((root / "ready").iterdir()), [])

    async def test_failed_previous_broadcast_is_not_appended_to_new_broadcast(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
            config = Config([channel], str(root), retry_seconds=0.001, poll_seconds=0.001)
            wait = AsyncMock(side_effect=["one", "two", asyncio.CancelledError])
            fake_capture = AsyncMock(side_effect=[1, 0])
            with patch("recorder.monitor.wait_for_live", wait), patch("recorder.monitor.capture", fake_capture):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(len(list((root / "recording").iterdir())), 2)
            self.assertEqual(len(list((root / "ready").iterdir())), 2)

    async def test_channel_errors_are_retried_without_stopping_monitor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
            config = Config([channel], str(root), retry_seconds=0.001, poll_seconds=0.001)
            wait = AsyncMock(side_effect=["one", "one", "two", asyncio.CancelledError])
            fake_capture = AsyncMock(side_effect=[OSError("spawn failed"), 0, 0])
            real_finish = Recording.finish
            failures = [FileExistsError("ready pair exists")]

            def finish(recording: Recording) -> None:
                if failures:
                    raise failures.pop()
                real_finish(recording)

            with (
                patch("recorder.monitor.wait_for_live", wait),
                patch("recorder.monitor.capture", fake_capture),
                patch.object(Recording, "finish", finish),
            ):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(fake_capture.await_count, 3)
            self.assertEqual(len(list((root / "recording").iterdir())), 2)
            self.assertEqual(len(list((root / "ready").iterdir())), 2)

    async def test_streamlink_handles_waiting(self):
        channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
        config = Config([channel])
        process = AsyncMock()
        process.returncode = 0
        process.communicate.return_value = (json.dumps({"metadata": {"id": "123"}}).encode(), None)
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
            self.assertEqual(await wait_for_live(channel, config), "123")
        args = spawn.call_args.args
        self.assertIn("--retry-max=0", args)
        self.assertIn("--retry-streams=30", args)

    async def test_capture_appends_and_stops_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            channel = Channel("https://www.twitch.tv/alice", "Alice", "UTC")
            config = Config([channel], directory)
            recording = Recording.start(config.root, channel, "b")
            recording.video.write_bytes(b"previous")
            stopped = asyncio.Event()

            async def chat(*args: object) -> None:
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

            process = AsyncMock()
            process.returncode = 0
            process.wait.return_value = 0

            async def spawn(*args: str, **kwargs: Any) -> AsyncMock:
                self.assertNotIn("--hls-live-restart", args)
                kwargs["stdout"].write(b"new")
                return process

            with patch("recorder.streams._record_chat", chat), patch("asyncio.create_subprocess_exec", spawn):
                self.assertEqual(await capture(channel, config, recording), 0)
            self.assertTrue(stopped.is_set())
            self.assertEqual(recording.video.read_bytes(), b"previousnew")

    async def test_youtube_live_check_uses_live_url(self):
        channel = Channel("https://www.youtube.com/@alice")
        process = AsyncMock()
        process.returncode = 0
        process.communicate.return_value = (json.dumps({"metadata": {"id": "abcdefghijk"}}).encode(), None)
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
            self.assertEqual(await wait_for_live(channel, Config([channel])), "abcdefghijk")
        self.assertIn("https://www.youtube.com/@alice/live", spawn.call_args.args)

    async def test_youtube_capture_records_video_only(self):
        with tempfile.TemporaryDirectory() as directory:
            channel = Channel("https://www.youtube.com/@alice")
            config = Config([channel], directory)
            recording = Recording.start(config.root, channel, "abcdefghijk")
            chat = AsyncMock()
            with (
                patch("recorder.streams._record_chat", chat),
                patch("recorder.streams._record_video", AsyncMock(return_value=0)),
            ):
                self.assertEqual(await capture(channel, config, recording), 0)
            chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
