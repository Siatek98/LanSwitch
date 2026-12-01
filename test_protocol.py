"""Pairing limits, emergency return and event forwarding of the Linux host."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import server


class PairingTests(unittest.TestCase):
    def setUp(self):
        path = tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        conf = patch.object(server, "CONF", Path(path.name))
        conf.start()
        self.addCleanup(conf.stop)
        self.hub = server.Hub({"trusted": {}, "trigger": None})

    def test_malformed_identity_is_rejected(self):
        self.hub.pair()
        for token, name in (("a"*63, "x"), ("A"*64, "x"), ("a"*64, ""), ("a"*64, "x\n"), ("a"*64, "x"*65)):
            with self.subTest(token=token, name=name):
                self.assertEqual(self.hub.authenticate(token, name, self.hub.code), ("INVALID", None))
        self.assertEqual(self.hub.config["trusted"], {})

    def test_code_is_locked_after_eight_wrong_attempts(self):
        self.hub.pair()
        wrong = "00000000" if self.hub.code != "00000000" else "11111111"
        for _ in range(8):
            self.assertEqual(self.hub.authenticate("a"*64, "laptop", wrong)[0], "WRONG")
        self.assertEqual(self.hub.authenticate("a"*64, "laptop", self.hub.code)[0], "EXPIRED")

    def test_code_expires_after_five_minutes(self):
        with patch("server.time.monotonic", return_value=100):
            self.hub.pair()
        with patch("server.time.monotonic", return_value=400):
            self.assertEqual(self.hub.authenticate("a"*64, "laptop", self.hub.code)[0], "EXPIRED")

    def test_failed_save_does_not_leave_a_trusted_client(self):
        self.hub.pair()
        with patch("server.save_config", side_effect=OSError), self.assertRaises(OSError):
            self.hub.authenticate("a"*64, "laptop", self.hub.code)
        self.assertEqual(self.hub.config["trusted"], {})

    def test_unpaired_client_is_told_to_pair_and_disconnected(self):
        async def scenario():
            reader = asyncio.StreamReader()
            reader.feed_data(json.dumps(["a"*64, "laptop", ""]).encode() + b"\n")
            writer = Mock()
            writer.get_extra_info.return_value = None

            async def done():
                pass
            writer.drain.side_effect = writer.wait_closed.side_effect = done
            await self.hub.client(reader, writer)
            return writer
        writer = asyncio.run(scenario())
        writer.write.assert_called_once_with(b"PAIR\n")
        writer.close.assert_called_once()
        self.assertEqual(self.hub.peers, {})


class ForwardingTests(unittest.TestCase):
    def setUp(self):
        self.hub = Mock()
        self.hub.config = {"trigger": None}
        with patch("server.asyncio.get_running_loop"):
            self.inputs = server.Inputs(self.hub, server.DEFAULT_USB)
        self.inputs.held[3] = set()
        self.inputs.pending[3] = bytearray()

    def test_report_is_forwarded_only_after_sync(self):
        self.hub.active = True
        self.inputs.event(3, server.REL, 0, 5)
        self.inputs.event(3, server.KEY, 30, 1)
        self.hub.send.assert_not_called()
        self.inputs.event(3, server.SYN, 0, 0)
        frames = list(server.FRAME.iter_unpack(self.hub.send.call_args.args[0]))
        self.assertEqual(frames, [(server.REL, 0, 5), (server.KEY, 30, 1), (0, 0, 0)])

    def test_nothing_is_forwarded_while_local(self):
        self.hub.active = False
        self.inputs.event(3, server.KEY, 30, 1)
        self.inputs.event(3, server.SYN, 0, 0)
        self.hub.send.assert_not_called()

    def test_both_shifts_and_escape_return_control(self):
        self.hub.active = True
        for code in (42, 54, 1):
            self.inputs.event(3, server.KEY, code, 1)
        self.hub.local.assert_called_once()

    def test_dropped_kernel_events_return_control(self):
        self.hub.active = True
        self.inputs.event(3, server.KEY, 30, 1)
        self.inputs.event(3, server.SYN, 3, 0)
        self.hub.local.assert_called_once()
        self.assertEqual((self.inputs.held[3], bytes(self.inputs.pending[3])), (set(), b""))


if __name__ == "__main__":
    unittest.main()
