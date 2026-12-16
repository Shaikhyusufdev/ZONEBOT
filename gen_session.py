import asyncio

# Python 3.14+ no longer creates a default event loop; Pyrogram needs one at import time.
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

from pyrogram import Client


async def main():
    api_id = int(input("API_ID: "))
    api_hash = input("API_HASH: ").strip()
    async with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as app:
        print(await app.export_session_string())


loop.run_until_complete(main())