"""Offline wire behavior: no sockets, Home Assistant or installed packages."""

import asyncio
import unittest
from unittest.mock import patch

from support import FakeSoundbar, api


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.device = FakeSoundbar()
        self.client = api.SoundbarClient(self.device.post)

    async def test_setup_only_authenticates_and_reads(self):
        state = await self.client.get_state()
        self.assertEqual(state, api.SoundbarState(True, 10, False, "TV ARC"))
        self.assertEqual([x[0] for x in self.device.calls], [
            "createAccessToken", "powerControl", "getVolume", "getMute", "inputSelectControl"
        ])
        self.assertTrue(all(set(p) <= {"AccessToken"} for _, p in self.device.calls))

    async def test_status_works_in_standby(self):
        self.device.power = "powerOff"
        self.device.source = "D_IN"
        state = await self.client.get_state()
        self.assertFalse(state.power)
        self.assertEqual(state.source, "D.IN")
        self.assertEqual(state.volume, 10)

    async def test_one_token_shared_across_polls(self):
        await self.client.get_state()
        await self.client.get_state()
        self.assertEqual(self.device.tokens, 1)

    async def test_explicit_error_renews_once(self):
        self.device.reject_once = "powerControl"
        self.assertTrue((await self.client.get_state()).power)
        self.assertEqual(self.device.tokens, 2)

    async def test_persistent_rejection_is_bounded_and_sanitized(self):
        self.device.always_reject = "powerControl"
        with self.assertRaises(api.Rejected) as error:
            await self.client.get_state()
        self.assertEqual(self.device.tokens, 2)
        self.assertNotIn("synthetic-private", str(error.exception))

    async def test_transport_timeout_never_retries_command(self):
        async def post(payload):
            if payload["method"] == "volumeControl":
                self.device.calls.append(("volumeControl", {}))
                raise api.ConnectionFailed("Local request timed out.")
            return await self.device.post(payload)

        self.client = api.SoundbarClient(post)
        with self.assertRaises(api.ConnectionFailed):
            await self.client.set_volume(11)
        self.assertEqual(sum(m == "volumeControl" for m, _ in self.device.calls), 1)
        self.assertEqual(self.device.tokens, 1)

    async def test_absolute_volume_reads_back(self):
        state = await self.client.set_volume(14)
        self.assertEqual(state.volume, 14)
        self.assertFalse(any(m == "remoteKeyControl" for m, _ in self.device.calls))

    async def test_unsupported_absolute_volume_uses_bounded_keys(self):
        self.device.setter_mode = "unsupported"
        self.assertEqual((await self.client.set_volume(12)).volume, 12)
        self.assertEqual(sum(m == "remoteKeyControl" for m, _ in self.device.calls), 2)

    async def test_ignored_absolute_write_uses_readback_not_ack(self):
        self.device.setter_mode = "ignored"
        self.assertEqual((await self.client.set_volume(9)).volume, 9)

    async def test_large_fallback_refused_before_sending_keys(self):
        self.device.setter_mode = "unsupported"
        with self.assertRaises(api.NotConfirmed):
            await self.client.set_volume(80)
        self.assertEqual(self.device.volume, 10)
        self.assertFalse(any(m == "remoteKeyControl" for m, _ in self.device.calls))

    async def test_stalled_fallback_stops_after_first_failed_step(self):
        self.device.setter_mode = "unsupported"
        self.device.ignore_keys = True
        with self.assertRaises(api.NotConfirmed):
            await self.client.set_volume(12)
        self.assertEqual(sum(m == "remoteKeyControl" for m, _ in self.device.calls), 1)

    async def test_invalid_volumes_send_nothing(self):
        for value in (True, -1, 101, 2.5, "10", float("nan")):
            with self.assertRaises(ValueError):
                await self.client.set_volume(value)
        self.assertEqual(self.device.calls, [])

    async def test_volume_steps_clamp_at_limits(self):
        self.device.volume = 100
        self.assertEqual((await self.client.step_volume(1)).volume, 100)
        self.assertFalse(any(m == "volumeControl" for m, _ in self.device.calls))

    async def test_mute_is_absolute_and_noop_is_not_toggled(self):
        await self.client.set_mute(True)
        await self.client.set_mute(True)
        self.assertTrue(self.device.mute)
        self.assertEqual(sum(m == "muteControl" for m, _ in self.device.calls), 1)

    async def test_ignored_mute_is_not_reported_successful(self):
        self.device.ignore_mute = True
        with self.assertRaises(api.NotConfirmed):
            await self.client.set_mute(True)

    async def test_boolean_status_is_strict(self):
        self.device.mute = "false"
        with self.assertRaises(api.Rejected):
            await self.client.get_state()

    async def test_bad_volume_response_rejected(self):
        for value in ("101", "-1", True, "synthetic-private-value", {}):
            self.device.overrides["getVolume"] = {"result": {"volume": value}}
            with self.assertRaises(api.Rejected):
                await self.client.get_state()

    async def test_invalid_result_shape_rejected(self):
        self.device.overrides["powerControl"] = {"result": "synthetic-private-value"}
        with self.assertRaises(api.Rejected) as error:
            await self.client.get_state()
        self.assertNotIn("synthetic-private", str(error.exception))

    async def test_oversized_numeric_volume_is_a_controlled_error(self):
        for value in ("9" * 5000, "0" * 5000):
            with self.subTest(digit=value[0]):
                self.device.overrides["getVolume"] = {"result": {"volume": value}}
                with self.assertRaises(api.Rejected) as error:
                    await self.client.get_state()
                self.assertNotIn(value, str(error.exception))

    async def test_false_success_rejected(self):
        self.device.overrides["powerControl"] = {"result": {"success": False}}
        with self.assertRaises(api.Rejected):
            await self.client.get_state()

    async def test_unknown_source_does_not_expose_raw_value(self):
        self.device.source = "synthetic-private-value"
        self.assertIsNone((await self.client.get_state()).source)
        with self.assertRaises(api.Rejected):
            await self.client.next_input()

    async def test_direct_input_selection_and_next_input_wrap(self):
        self.assertEqual((await self.client.select_source("D.IN")).source, "D.IN")
        self.assertEqual((await self.client.next_input()).source, "TV ARC")
        self.assertEqual(self.device.source, "E_ARC")

    async def test_observed_arc_spelling_is_retained(self):
        self.device.source = "ARC"
        await self.client.get_state()
        await self.client.select_source("D.IN")
        await self.client.next_input()
        self.assertEqual(self.device.source, "ARC")

    async def test_unconfirmed_input_rejected(self):
        self.device.ignore_input = True
        with self.assertRaises(api.NotConfirmed):
            await self.client.select_source("D.IN")

    async def test_input_change_waits_for_delayed_readback_without_resending(self):
        self.device.input_read_lag = 2
        with patch.object(api, "SOURCE_CONFIRM_DELAY", 0):
            state = await self.client.select_source("D.IN")
        self.assertEqual(state.source, "D.IN")
        writes = [p for m, p in self.device.calls
                  if m == "inputSelectControl" and "inputSource" in p]
        self.assertEqual(len(writes), 1)

    async def test_next_input_waits_without_advancing_twice(self):
        self.device.input_read_lag = 2
        with patch.object(api, "SOURCE_CONFIRM_DELAY", 0):
            state = await self.client.next_input()
        self.assertEqual(state.source, "HDMI1")
        writes = [p for m, p in self.device.calls
                  if m == "inputSelectControl" and "inputSource" in p]
        self.assertEqual(len(writes), 1)

    async def test_input_confirmation_stops_after_bounded_reads(self):
        self.device.input_read_lag = 100
        with patch.object(api, "SOURCE_CONFIRM_DELAY", 0):
            with self.assertRaises(api.NotConfirmed):
                await self.client.select_source("D.IN")
        reads = [p for m, p in self.device.calls
                 if m == "inputSelectControl" and "inputSource" not in p]
        self.assertLessEqual(len(reads), 5)
        writes = [p for m, p in self.device.calls
                  if m == "inputSelectControl" and "inputSource" in p]
        self.assertEqual(len(writes), 1)

    async def test_invalid_input_is_not_sent(self):
        with self.assertRaises(ValueError):
            await self.client.select_source("HDMI2")
        self.assertEqual(self.device.calls, [])

    async def test_power_off_requires_readback(self):
        self.assertFalse((await self.client.turn_off()).power)
        self.device.power = "powerOn"
        self.device.ignore_power = True
        with self.assertRaises(api.NotConfirmed):
            await self.client.turn_off()

    async def test_no_power_on_entry_point(self):
        self.assertFalse(hasattr(self.client, "turn_on"))

    async def test_concurrent_reads_and_commands_are_serialized(self):
        await asyncio.gather(self.client.get_state(), self.client.set_volume(12), self.client.get_state())
        self.assertEqual(self.device.max_active, 1)
        self.assertEqual(self.device.tokens, 1)

    async def test_operation_deadline_is_sanitized(self):
        async def hang(payload):
            await asyncio.Event().wait()

        with patch.object(api, "OPERATION_SECONDS", 0.01):
            with self.assertRaises(api.ConnectionFailed):
                await api.SoundbarClient(hang).get_state()

    async def test_cancellation_propagates_and_releases_lock(self):
        entered = asyncio.Event()

        async def hang(payload):
            entered.set()
            await asyncio.Event().wait()

        client = api.SoundbarClient(hang)
        task = asyncio.create_task(client.get_state())
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(client._lock.locked())
