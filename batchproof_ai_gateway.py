"""Local AI Gateway for BatchProof: auth, routing, rate limiting, caching, and inference economics."""
from __future__ import annotations

import hashlib
import json
import time
from collections import deque
import urllib.request


class GatewayAuthError(PermissionError):
    pass


class GatewayRateLimitError(RuntimeError):
    pass


class GatewayRouteError(ValueError):
    pass


class AIGateway:
    """Local control point for model calls. Zero external network calls by default."""

    def __init__(
        self,
        *,
        allowed_models: tuple[str, ...] = ("deterministic",),
        api_key: str | None = None,
        max_calls_per_minute: int = 60,
        allow_ollama: bool = False,
        ollama_url: str = "http://127.0.0.1:11434/api/generate",
        cost_per_1k_input_usd: float = 0.0,
        cost_per_1k_output_usd: float = 0.0,
    ):
        self.allowed_models = set(allowed_models)
        self.api_key = api_key
        self.max_calls_per_minute = max_calls_per_minute
        self.allow_ollama = allow_ollama
        self.ollama_url = ollama_url
        self.cost_per_1k_input_usd = cost_per_1k_input_usd
        self.cost_per_1k_output_usd = cost_per_1k_output_usd
        self._timestamps: deque[float] = deque()
        self._cache: dict[str, dict] = {}
        self.logs: list[dict] = []
        self.stats = {
            "calls": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "rate_limited": 0,
            "auth_rejected": 0,
            "total_latency_ms": 0.0,
        }

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        return max(1, (len(text) + 3) // 4) if text else 0

    def _check_auth(self, token: str | None) -> None:
        if self.api_key is not None and token != self.api_key:
            self.stats["auth_rejected"] += 1
            raise GatewayAuthError("Invalid AI Gateway token")

    def _check_rate_limit(self, now: float) -> None:
        cutoff = now - 60.0
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_calls_per_minute:
            self.stats["rate_limited"] += 1
            raise GatewayRateLimitError("AI Gateway rate limit exceeded")
        self._timestamps.append(now)

    def _check_route(self, model: str) -> str:
        if model == "deterministic":
            return "deterministic"
        # Check the exact requested name before stripping the transport prefix.
        if (self.allow_ollama is True and isinstance(model, str)
                and model in self.allowed_models and model.removeprefix("ollama:").strip()):
            return "ollama"
        raise GatewayRouteError(f"Model not allowed by AI Gateway policy: {model}")

    def invoke(
        self,
        *,
        model: str = "deterministic",
        prompt: str,
        purpose: str = "general",
        token: str | None = None,
        deterministic_fn=None,
        json_format: bool = False,
        timeout: int = 10,
    ) -> dict:
        t0 = time.perf_counter()
        now = time.time()
        self._check_auth(token)
        route = self._check_route(model)
        request = json.dumps([model, purpose, prompt, json_format if route == "ollama" else None])
        cache_key = hashlib.sha256(request.encode("utf8")).hexdigest()
        in_tok = self._estimate_tokens(prompt)

        if cache_key in self._cache:
            cached = self._cache[cache_key]
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            self.stats["calls"] += 1
            self.stats["cache_hits"] += 1
            self.stats["total_latency_ms"] = round(self.stats["total_latency_ms"] + latency_ms, 3)
            entry = {
                "ts": int(now),
                "model": model,
                "route": route,
                "purpose": purpose,
                "cache": "hit",
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "latency_ms": latency_ms,
                "status": "ok",
            }
            self.logs.append(entry)
            return {"text": cached["text"], "cache": "hit", "meta": entry}

        self._check_rate_limit(now)
        self.stats["calls"] += 1
        self.stats["cache_misses"] += 1

        if route == "deterministic":
            text = deterministic_fn(prompt) if deterministic_fn else ""
        else:
            ollama_model = model.removeprefix("ollama:")
            text = self._call_ollama(ollama_model, prompt, json_format=json_format, timeout=timeout)

        out_tok = self._estimate_tokens(text)
        cost = round(
            (in_tok / 1000.0) * self.cost_per_1k_input_usd
            + (out_tok / 1000.0) * self.cost_per_1k_output_usd,
            6,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        self.stats["input_tokens"] += in_tok
        self.stats["output_tokens"] += out_tok
        self.stats["estimated_cost_usd"] = round(self.stats["estimated_cost_usd"] + cost, 6)
        self.stats["total_latency_ms"] = round(self.stats["total_latency_ms"] + latency_ms, 3)

        self._cache[cache_key] = {"text": text}
        entry = {
            "ts": int(now),
            "model": model,
            "route": route,
            "purpose": purpose,
            "cache": "miss",
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost,
            "latency_ms": latency_ms,
            "status": "ok",
        }
        self.logs.append(entry)
        return {"text": text, "cache": "miss", "meta": entry}

    def _call_ollama(self, model: str, prompt: str, *, json_format: bool, timeout: int) -> str:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        payload = {"model": model, "prompt": prompt, "stream": False}
        if json_format:
            payload["format"] = "json"
        body = json.dumps(payload).encode("utf8")
        request = urllib.request.Request(self.ollama_url, body, {"Content-Type": "application/json"})
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(65536)
        parsed = json.loads(raw)
        resp = parsed.get("response")
        if not isinstance(resp, str):
            raise ValueError("Invalid local model response")
        return resp

    def economics(self) -> dict:
        calls = self.stats["calls"]
        avg_ms = round(self.stats["total_latency_ms"] / calls, 3) if calls else 0.0
        hit_rate = round(self.stats["cache_hits"] / calls, 4) if calls else 0.0
        return {
            **self.stats,
            "cache_hit_rate": hit_rate,
            "avg_latency_ms": avg_ms,
            "recent_logs": self.logs[-20:],
        }
