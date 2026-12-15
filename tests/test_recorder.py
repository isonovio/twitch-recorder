import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from recorder.config import Channel, Config, load_config
from recorder.monitor import monitor
from recorder.recording import Recording, instance_lock
from recorder.streams import capture, wait_for_live


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.channel = Channel("Alice_test", "alice", "America/New_York")
        self.now = datetime(2026, 10, 6, 2, tzinfo=UTC)

    def test_timezone_numbering_from_both_directories(self):
        first = Recording.start(self.root, self.channel, self.now)
        self.assertEqual(first.video.name, "2026-10-05-1--Alice_test--streamlink.ts")
        first.finish()
        second = Recording.start(self.root, self.channel, self.now)
        self.assertEqual(second.video.name, "2026-10-05-2--Alice_test--streamlink.ts")
        third = Recording.start(self.root, self.channel, self.now)
        self.assertEqual(third.video.name, "2026-10-05-3--Alice_test--streamlink.ts")
        self.assertEqual(third.chat.name, "2026-10-05-3--Alice_test--streamlink.jsonl")
        tomorrow = datetime(2026, 10, 6, 12, tzinfo=UTC)
        next_day = Recording.start(self.root, self.channel, tomorrow)
        self.assertEqual(next_day.video.name, "2026-10-06-1--Alice_test--streamlink.ts")

    def test_counter_uses_maximum_and_chat_only_reservation(self):
        directory = self.root / "ready"
        directory.mkdir()
        (directory / "2026-10-05-7--Alice_test--streamlink.jsonl").touch()
        (directory / "2026-10-05-999--Alice--streamlink.ts").touch()
        result = Recording.start(self.root, self.channel, self.now)
        self.assertEqual(result.video.name, "2026-10-05-8--Alice_test--streamlink.ts")

    def test_never_overwrites_ready_pair(self):
        recording = Recording.start(self.root, self.channel, self.now)
        (self.root / "ready" / recording.chat.name).write_text("existing")
        with self.assertRaises(FileExistsError):
            recording.finish()
        self.assertTrue(recording.video.exists())
        self.assertTrue(recording.chat.exists())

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
            path.write_text('data_dir="captures"\n[[channels]]\nname="Alice"\ntwitch_channel="alice"\ntimezone="UTC"\n')
            config = load_config(path)
            self.assertIsInstance(config, Config)
            self.assertIsInstance(config.channels[0], Channel)
            self.assertEqual(config.root, Path(directory).resolve() / "captures")
            self.assertEqual(config.poll_seconds, 30)

    def test_invalid_field_type_and_domain_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            entry = '[[channels]]\nname="Alice"\ntwitch_channel="alice"\ntimezone="UTC"\n'
            for text in (
                'poll_seconds="fast"\n' + entry,
                "poll_seconds=0\n" + entry,
                entry.replace('name="Alice"', "name=123"),
                entry.replace('name="Alice"', 'name="../Alice"'),
                entry.replace('timezone="UTC"', 'timezone="Nowhere/City"'),
                'quality=""\n' + entry,
                "channels=[]\n",
                entry + entry,
            ):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    load_config(path)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_appends_and_finished_broadcast_restarts_numbered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("Alice", "alice", "UTC")
            config = Config([channel], str(root), poll_seconds=0.001, retry_seconds=0.001)
            captured = []

            async def capture(channel, config, recording):
                captured.append(recording)
                with recording.video.open("ab") as file:
                    file.write(b"ts-data")
                return 1 if len(captured) == 1 else 0

            wait = AsyncMock(
                side_effect=[
                    "one",
                    RuntimeError("network failure"),
                    "one",
                    "one",
                    "two",
                    asyncio.CancelledError,
                ]
            )
            with (
                patch("recorder.monitor.wait_for_live", wait),
                patch("recorder.monitor.capture", capture),
            ):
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
            channel = Channel("Alice", "alice", "UTC")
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
            channel = Channel("Alice", "alice", "UTC")
            config = Config([channel], str(root), retry_seconds=0.001, poll_seconds=0.001)
            wait = AsyncMock(side_effect=["one", "two", asyncio.CancelledError])
            capture = AsyncMock(side_effect=[1, 0])
            with (
                patch("recorder.monitor.wait_for_live", wait),
                patch("recorder.monitor.capture", capture),
            ):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(len(list((root / "recording").iterdir())), 2)
            self.assertEqual(len(list((root / "ready").iterdir())), 2)

    async def test_channel_errors_are_retried_without_stopping_monitor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel = Channel("Alice", "alice", "UTC")
            config = Config([channel], str(root), retry_seconds=0.001, poll_seconds=0.001)
            wait = AsyncMock(side_effect=["one", "one", "two", asyncio.CancelledError])
            capture = AsyncMock(side_effect=[OSError("spawn failed"), 0, 0])
            real_finish = Recording.finish
            failures = [FileExistsError("ready pair exists")]

            def finish(recording):
                if failures:
                    raise failures.pop()
                real_finish(recording)

            with (
                patch("recorder.monitor.wait_for_live", wait),
                patch("recorder.monitor.capture", capture),
                patch.object(Recording, "finish", finish),
            ):
                with self.assertRaises(asyncio.CancelledError):
                    await monitor(channel, config)
            self.assertEqual(capture.await_count, 3)
            self.assertEqual(len(list((root / "recording").iterdir())), 2)
            self.assertEqual(len(list((root / "ready").iterdir())), 2)

    async def test_streamlink_handles_waiting(self):
        channel = Channel("Alice", "alice", "UTC")
        config = Config([channel])
        process = AsyncMock()
        process.returncode = 0
        process.communicate.return_value = (json.dumps({"metadata": {"id": "123"}}).encode(), None)
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
            self.assertEqual(await wait_for_live(channel, config), "123")
        args = spawn.call_args.args
        self.assertEqual(args[args.index("--retry-max") + 1], "0")
        self.assertIn("--retry-streams", args)

    async def test_capture_appends_and_stops_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            channel = Channel("Alice", "alice", "UTC")
            config = Config([channel], directory)
            recording = Recording.start(config.root, channel)
            recording.video.write_bytes(b"previous")
            stopped = asyncio.Event()

            async def chat(*args):
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

            process = AsyncMock()
            process.returncode = 0
            process.wait.return_value = 0

            async def spawn(*args, **kwargs):
                self.assertNotIn("--hls-live-restart", args)
                kwargs["stdout"].write(b"new")
                return process

            with (
                patch("recorder.streams.record_chat", chat),
                patch("asyncio.create_subprocess_exec", spawn),
            ):
                self.assertEqual(await capture(channel, config, recording), 0)
            self.assertTrue(stopped.is_set())
            self.assertEqual(recording.video.read_bytes(), b"previousnew")


if __name__ == "__main__":
    unittest.main()
