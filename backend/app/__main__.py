"""Native launcher shared by start.bat and start.sh."""
import asyncio
import os
import webbrowser

import uvicorn

from .main import create_app


async def run():
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=8000, access_log=False)
    server = uvicorn.Server(config)
    service = asyncio.create_task(server.serve())
    while not service.done() and not server.started:
        await asyncio.sleep(0.05)
    if server.started and os.environ.get("STUDY_NO_BROWSER") != "1":
        await asyncio.to_thread(webbrowser.open, "http://127.0.0.1:8000/")
    await service
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(run())
