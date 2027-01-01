import unittest
from unittest.mock import patch

from batchproof_ai_gateway import AIGateway, GatewayRouteError


class GatewayPolicyTests(unittest.TestCase):
    def setUp(self):
        self.provider = patch.object(AIGateway, "_call_ollama", return_value="ok")
        self.call = self.provider.start()
        self.addCleanup(self.provider.stop)

    def test_denial_precedes_transport_and_accounting(self):
        for enabled, model in [(False, "local"), (True, "other"), (True, "ollama:local"),
                               (True, ""), (True, "ollama: ")]:
            with self.subTest(enabled=enabled, model=model):
                gateway = AIGateway(allow_ollama=enabled, allowed_models=("local", "", "ollama: "))
                before = gateway.economics().copy()
                with self.assertRaises(GatewayRouteError):
                    gateway.invoke(model=model, prompt="synthetic")
                self.assertEqual(gateway.economics(), before)
                self.call.assert_not_called()

    def test_revocation_precedes_cache_lookup(self):
        for model in ("local", "ollama:local"):
            with self.subTest(model=model):
                self.call.reset_mock()
                gateway = AIGateway(allow_ollama=True, allowed_models=(model,), cost_per_1k_input_usd=1)
                self.assertGreater(gateway.invoke(model=model, prompt="example")["meta"]["cost_usd"], 0)
                self.assertEqual(gateway.invoke(model=model, prompt="example")["meta"]["cost_usd"], 0)
                gateway.allow_ollama = False
                with self.assertRaises(GatewayRouteError):
                    gateway.invoke(model=model, prompt="example")
                self.call.assert_called_once()

    def test_deterministic_fallback_stays_local(self):
        gateway = AIGateway(allowed_models=())
        self.assertEqual(gateway.invoke(prompt="example", deterministic_fn=str.upper)["text"], "EXAMPLE")
        self.call.assert_not_called()

    def test_cache_respects_requested_format(self):
        gateway = AIGateway(allow_ollama=True, allowed_models=("local",), cost_per_1k_input_usd=1)
        self.call.side_effect = ["plain", '{"ok":true}']
        plain, structured, repeated = [
            gateway.invoke(model="local", prompt="status", json_format=mode)
            for mode in (False, True, True)
        ]
        self.assertEqual([x["cache"] for x in (plain, structured, repeated)], ["miss", "miss", "hit"])
        self.assertEqual(structured["text"], '{"ok":true}')
        self.assertEqual(repeated["text"], structured["text"])
        self.assertEqual(repeated["meta"]["cost_usd"], 0)
        self.assertEqual(self.call.call_count, 2)

    def test_cache_preserves_field_boundaries(self):
        gateway = AIGateway()
        gateway.invoke(purpose="review|refund", prompt="status", deterministic_fn=str.upper)
        result = gateway.invoke(purpose="review", prompt="refund|status", deterministic_fn=str.upper)
        self.assertEqual(result["text"], "REFUND|STATUS")
