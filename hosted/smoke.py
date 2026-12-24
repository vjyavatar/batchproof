"""Run against localhost or provide the complete streamable HTTP URL."""
import asyncio
import json
import sys
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def run(url):
    async with streamable_http_client(url) as (rx,tx,_):
        async with ClientSession(rx,tx) as session:
            hello = await session.initialize()
            tools = (await session.list_tools()).tools
            print(hello.serverInfo.name, [t.name for t in tools])
            assert len(tools)==3 and all(t.annotations.readOnlyHint for t in tools)
            async def call(name, **kwargs):
                res = await session.call_tool(name,kwargs)
                assert not res.isError, res.content
                return res.structuredContent or json.loads(res.content[0].text)
            for scenario,count in [("mixed",96),("updated",97),("clean",100)]:
                r = await call("batchproof_demo",scenario=scenario)
                assert r["verified"]==count
            for scenario in ["duplicate_payment","amount_mismatch","refund_integrity","matched"]:
                r = await call("openbusinessguard_demo",scenario=scenario)
                assert [i["rule"] for i in r["findings"]]==([] if scenario=="matched" else [scenario])
            r = await call("check_batch_indices",expected_count=3,completed=[1,2,2,4])
            assert r["review"]=={"2":"duplicate","3":"missing"} and r["unexpected"]==[4]
            assert (await call("check_batch_indices",expected_count=2,completed=[2,1]))["status"]=="VERIFIED"
            for args in [{"expected_count":501,"completed":[]},{"expected_count":2,"completed":["bad"]}]:
                assert (await session.call_tool("check_batch_indices",args)).isError
            print("11 cases passed")


if __name__=="__main__":
    asyncio.run(run(sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8766/mcp"))
