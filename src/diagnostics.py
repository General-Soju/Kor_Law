"""Real stdio handshake; a config entry alone is not a connection test."""
import asyncio
import os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import integrations


async def _check():
    command, args = integrations.command()
    async with asyncio.timeout(35):
        async with stdio_client(StdioServerParameters(command=command, args=args, env=dict(os.environ))) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool('get_target_laws', {})
                if result.isError:
                    raise RuntimeError('법령 목록 도구 호출 실패')
                return f'MCP 실검증 성공 · 초기화 / 도구 {len(tools.tools)}개 / 보유 법령 조회 완료'


def check_mcp():
    return asyncio.run(_check())
