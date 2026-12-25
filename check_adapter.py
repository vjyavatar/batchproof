"""Exercise actual framework dispatch locally without API keys."""
import asyncio
import json
from pathlib import Path
import sys
import batchproof_tools as bp


async def invoke(name):
    args = ("goals.json", "demo.db")
    if name == "langchain":
        return bp.langchain_tool(*args).invoke({})
    if name == "crewai":
        return bp.crewai_tool(*args).run()
    if name == "openai":
        from agents.tool_context import ToolContext
        tool = bp.openai_tool(*args)
        return await tool.on_invoke_tool(ToolContext(context=None, tool_name=tool.name, tool_call_id="check1", tool_arguments="{}"), "{}")
    if name == "mcp":
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable,
            args=["-m", "batchproof_tools", args[0], "--db", args[1]])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                names = [t.name for t in tools]
                assert "verify_batch" in names
                assert set(names) == {"verify_batch", "list_agents", "run_agent_team"}
                verify_tool = next(t for t in tools if t.name == "verify_batch")
                assert not verify_tool.inputSchema.get("properties")
                result = await client.call_tool("verify_batch", {})
                assert not result.isError
                return result.content[0].text
    raise ValueError(name)


if __name__ == "__main__":
    result = json.loads(asyncio.run(invoke(sys.argv[1])))
    assert result == {"status":"REVIEW","verified":96,"total":100,
                      "issues":{"duplicate":1,"missing":1,"conflict":1,"pending":1}}, result
    print(result)
