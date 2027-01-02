"""Public, stateless MCP tools. No accounts or customer database."""
import os
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse
from batchproof import verify
from obg.engine import Engine


class SandboxMCP(FastMCP):
    async def call_tool(self, name, arguments):
        # FastMCP can decode JSON strings and discard extra fields before
        # validation. Reject ambiguous evidence before either transformation.
        if name == "check_batch_indices" and (
            not isinstance(arguments, dict)
            or set(arguments) != {"expected_count", "completed"}
            or not isinstance(arguments["completed"], list)
        ):
            raise ToolError("Provide only expected_count and a completed array.")
        return await super().call_tool(name, arguments)


hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "localhost")
hosts = [hostname, "127.0.0.1:*", "localhost:*"]
security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
    allowed_hosts=hosts, allowed_origins=["https://" + hostname, "https://batchproof.celesys.ai"])
mcp = SandboxMCP("BatchProof + OpenBusinessGuard",
    instructions="Public sandbox. Use synthetic data or anonymous indices only. Never submit credentials or personal data.",
    website_url="https://batchproof.celesys.ai/", host="0.0.0.0",
    port=int(os.getenv("PORT", "8766")), stateless_http=True,
    json_response=True, max_request_body_size=65536, transport_security=security)
safe = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False, idempotentHint=True)


@mcp.custom_route("/healthz", methods=["GET"])
async def health(request):
    return JSONResponse({"status":"ok","endpoint":"/mcp","mode":"public sandbox"})


@mcp.tool(annotations=safe)
def batchproof_demo(scenario: Literal["mixed","updated","clean"]="mixed") -> dict:
    """Verify 100 synthetic sends. Compare mixed, updated (99 clears) and clean."""
    goals = [dict(id=str(i),run="demo",state="sent") for i in range(1,101)]
    rows = {g["id"]:[g] for g in goals}
    if scenario != "clean":
        rows["97"] *= 2
        rows["98"] = [dict(goals[97],state="failed")]
        if scenario == "mixed":
            rows["99"] = [dict(goals[98],state="pending")]
        rows.pop("100")
    report = verify(goals,lambda _,key:rows.get(key,[]),rounds=1)
    return {"synthetic":True, **{k:report[k] for k in ("verified","total","status","review")}}


Index = Annotated[int, Field(strict=True, ge=1, le=500)]


@mcp.tool(annotations=safe)
def check_batch_indices(expected_count: Annotated[int,Field(strict=True,ge=1,le=500)],
                        completed: Annotated[list[Index],Field(max_length=1000)]) -> dict:
    """Check anonymous indices 1..expected_count against a supplied list. Only checks list consistency, never delivery. No personal or business identifiers."""
    goals = [dict(id=str(i),run="indices",state="done") for i in range(1,expected_count+1)]
    rows = {}
    for i in completed:
        if i <= expected_count:
            rows.setdefault(str(i),[]).append(goals[i-1])
    report = verify(goals,lambda _,key:rows.get(key,[]),rounds=1)
    extra = sorted({i for i in completed if i>expected_count})
    return {"scope":"supplied indices only","status":"REVIEW" if extra else report["status"],
            "verified":report["verified"],"total":expected_count,"review":report["review"],"unexpected":extra}


@mcp.tool(annotations=safe)
def openbusinessguard_demo(scenario: Literal["duplicate_payment","amount_mismatch","refund_integrity","matched"]="duplicate_payment") -> dict:
    """Run OpenBusinessGuard on a synthetic order and payments in USD cents. No provider access or corrective actions."""
    order = dict(id="order1",source="orders",kind="order.created",object_id="o1",
                 ref="demo",amount=1200,currency="USD",occurred=100)
    payment = dict(order,id="pay1",source="payments",kind="payment.succeeded",
                   object_id="p1",amount=900 if scenario=="amount_mismatch" else 1200)
    events = [order,payment]
    if scenario=="duplicate_payment":
        events.append(dict(payment,id="pay2",object_id="p2"))
    if scenario=="refund_integrity":
        events.append(dict(payment,id="refund",kind="payment.refunded",amount=1400))
    with TemporaryDirectory() as tmp:
        engine = Engine(tmp+"/demo.db")
        for event in events:
            engine.ingest(event,now=101)
        findings = engine.scan(now=102)["incidents"]
    return {"synthetic":True,"events":[[e["kind"],e["amount"]] for e in events],
            "unit":"USD cents","findings":[{k:r[k] for k in ("rule","title","recommendation")} for r in findings],
            "provider_actions":0}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
