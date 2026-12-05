"""Pick a responsive UDP discovery server for the built-in P2P configuration."""
import asyncio
import socket

from aioice import stun

DEFAULT = "stun:stun.l.google.com:19302"
ALTERNATE = "stun:stun.miwifi.com:3478"


async def binding_probe(uri):
    host, port = uri[5:].rsplit(":", 1)
    loop = asyncio.get_running_loop()
    request = stun.Message(stun.Method.BINDING, stun.Class.REQUEST)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            await loop.sock_connect(sock, (host, int(port)))
            await loop.sock_sendall(sock, bytes(request))
            response = stun.parse_message(await loop.sock_recv(sock, 2048))
            if (response.transaction_id == request.transaction_id
                    and response.message_method == stun.Method.BINDING
                    and response.message_class == stun.Class.RESPONSE
                    and "XOR-MAPPED-ADDRESS" in response.attributes):
                return uri
    except (OSError, ValueError):
        pass


async def select_stun(configured):
    if configured != DEFAULT:
        return configured
    tasks = [asyncio.create_task(binding_probe(uri)) for uri in (DEFAULT, ALTERNATE)]
    try:
        for result in asyncio.as_completed(tasks, timeout=1.5):
            uri = await result
            if uri:
                return uri
    except asyncio.TimeoutError:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return configured
