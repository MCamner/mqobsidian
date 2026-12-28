#!/usr/bin/env python3
"""Start an MCP server over stdio, list its tools and optionally call one.

Usage: mcp-probe.py [--call TOOL JSON] -- COMMAND [ARG...]

Run it with a Python that has the `mcp` package, such as the server's own
environment. The server is a private child process, so a running service and
its port are not touched. Exit: 0 call succeeded, 1 tool error, 2 bad usage.
"""

import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters  # type: ignore[import-not-found]
from mcp.client.stdio import stdio_client  # type: ignore[import-not-found]


async def probe(command: list[str], call: tuple[str, dict] | None) -> int:
    env = {**os.environ, "MQ_MCP_TRANSPORT": "stdio"}
    server = StdioServerParameters(command=command[0], args=command[1:], env=env)
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        names = sorted(tool.name for tool in (await session.list_tools()).tools)
        if call is None:
            print(f"{len(names)} tools")
            print("\n".join(names))
            return 0
        result = await session.call_tool(*call)
        print("isError:", bool(result.isError))
        for item in result.content:
            print(getattr(item, "text", f"<{item.type}>"))
        return 1 if result.isError else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--call", nargs=2, metavar=("TOOL", "JSON"))
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    call = None
    if args.call:
        try:
            arguments = json.loads(args.call[1])
        except json.JSONDecodeError as exc:
            parser.error(f"--call JSON is invalid: {exc}")
        if not isinstance(arguments, dict):
            parser.error("--call JSON must be an object")
        call = (args.call[0], arguments)
    return asyncio.run(probe(args.command, call))


if __name__ == "__main__":
    sys.exit(main())
