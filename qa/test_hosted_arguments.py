"""Exercise the public tool through the MCP protocol without opening a socket."""
import json
import unittest

from mcp.shared.memory import create_connected_server_and_client_session

from hosted.server import mcp


class HostedArgumentTests(unittest.IsolatedAsyncioTestCase):
    async def test_reject_malformed_or_unrecognized_index_evidence(self):
        async with create_connected_server_and_client_session(mcp) as session:
            for args in [
                {"expected_count": 2, "completed": "[1,2]"},
                {"expected_count": 2, "completed": [1, 2], "failed": [1]},
                {"expected_count": 2, "completed": [True, 2]},
                {"expected_count": 2},
            ]:
                with self.subTest(args=args):
                    result = await session.call_tool("check_batch_indices", args)
                    self.assertTrue(result.isError)

    async def test_anonymous_index_results_unchanged(self):
        async with create_connected_server_and_client_session(mcp) as session:
            for completed, expected in [([2, 1], "VERIFIED"), ([1, 1], "REVIEW"),
                                        ([1, 2, 3], "REVIEW"), ([], "REVIEW")]:
                with self.subTest(completed=completed):
                    result = await session.call_tool("check_batch_indices", {
                        "expected_count": 2, "completed": completed})
                    self.assertFalse(result.isError)
                    self.assertEqual(json.loads(result.content[0].text)["status"], expected)
