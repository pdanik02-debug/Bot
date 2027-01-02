"""Public Discord transport only. No user or bot login, IDs, tokens or guild interaction."""
import asyncio
import json

import aiohttp


async def check():
    results = {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        for name, url in (("OAuth_authorize_HTTP", "https://discord.com/oauth2/authorize"),
                          ("Gateway_HTTP","https://discord.com/api/v10/gateway")):
            try:
                async with session.get(url, allow_redirects=False) as response:
                    results[name] = response.status
                    if name == "Gateway_HTTP" and response.status == 200:
                        data = await response.json()
                        if data.get("url","").rstrip("/") != "wss://gateway.discord.gg":
                            raise ValueError("Unexpected endpoint")
                        async with session.ws_connect("wss://gateway.discord.gg/?v=10&encoding=json") as ws:
                            hello = await ws.receive_json(timeout=8)
                            results["hello"] = hello.get("op")
                            if hello.get("op") == 10:
                                await ws.send_json({"op":1,"d":None})
                                results["ack"] = (await ws.receive_json(timeout=8)).get("op")
            except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
                results[name+"_error"] = type(exc).__name__
    print("::notice::" + json.dumps(results))
    if results.get("ack") != 11 or results.get("OAuth_authorize_HTTP") != 200:
        raise SystemExit("Public transport incomplete. No authentication attempted.")


if __name__ == "__main__":
    asyncio.run(check())
