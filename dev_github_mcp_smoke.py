"""CI reads the exact fixture from the project's GitHub branch, not local disk."""
import asyncio
import json
import os
import sys
from app.github_mcp_bridge import real_mcp_smoke

async def main():
    owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
    result = await real_mcp_smoke(sys.argv[1],owner,repo,os.environ["GITHUB_REF"],
        "tests/fixtures/github_mcp_read_probe.txt",os.environ["GITHUB_PERSONAL_ACCESS_TOKEN"])
    data = json.loads(result["output"])
    if not any("CHAPPY_MCP_PROBE_20261128" in part for part in data["content"]):
        raise RuntimeError("expected remote fixture marker missing")
    print("Official GitHub MCP remote file read and function output: PASS")

if __name__ == "__main__":
    asyncio.run(main())
