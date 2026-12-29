"""HTTP boundaries with a fake session: no network or third-party imports."""

import asyncio
import unittest
from unittest.mock import patch

from support import FakeResponse, FakeSession, api


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_headers_redirect_and_tls_scope(self):
        session = FakeSession(FakeResponse())
        await api.make_post(session, "10.0.0.10")({"method": "example"})
        url, kwargs = session.calls[0]
        self.assertEqual(url, "https://10.0.0.10:1516/")
        self.assertEqual(kwargs["headers"]["Accept"], "application/json")
        self.assertFalse(kwargs["allow_redirects"])
        self.assertFalse(kwargs["ssl"])

    async def test_split_body_is_read_completely(self):
        session = FakeSession(FakeResponse((b'{"res', b'ult":', b'{}}')))
        self.assertEqual(await api.make_post(session, "10.0.0.10")({}), {"result": {}})

    async def test_redirect_is_refused(self):
        for status in (301, 302, 307, 401, 500):
            session = FakeSession(FakeResponse(status=status))
            with self.assertRaises(api.ConnectionFailed):
                await api.make_post(session, "10.0.0.10")({})

    async def test_untrusted_body_never_appears_in_errors(self):
        for raw in (b'synthetic-private-value', b'[]', b'"synthetic-private-value"'):
            session = FakeSession(FakeResponse((raw,)))
            with self.assertRaises(api.ConnectionFailed) as error:
                await api.make_post(session, "10.0.0.10")({})
            self.assertNotIn("synthetic-private", str(error.exception))

    async def test_response_size_is_bounded(self):
        session = FakeSession(FakeResponse((b"x" * (api.MAX_REPLY_BYTES + 1),)))
        with self.assertRaises(api.ConnectionFailed):
            await api.make_post(session, "10.0.0.10")({})

    async def test_timeout_has_fixed_error(self):
        class HangingResponse(FakeResponse):
            async def __aenter__(self):
                await asyncio.Event().wait()

        with patch.object(api, "REQUEST_SECONDS", 0.01):
            with self.assertRaises(api.ConnectionFailed) as error:
                await api.make_post(FakeSession(HangingResponse()), "10.0.0.10")({})
            self.assertEqual(str(error.exception), "Local HTTP request failed.")

    async def test_ipv6_is_bracketed(self):
        session = FakeSession(FakeResponse())
        await api.make_post(session, "fd00::10")({})
        self.assertEqual(session.calls[0][0], "https://[fd00::10]:1516/")

    async def test_reject_urls_dns_global_and_special_hosts(self):
        for host in ("https://10.0.0.10/", "user:password@10.0.0.10", "example.com",
                     "8.8.8.8", "127.0.0.1", "0.0.0.0", "224.0.0.1", "::", "::1"):
            with self.assertRaises(ValueError):
                api.make_post(FakeSession(FakeResponse()), host)
