"""What keeps one visitor from using up a shared server, and search words out of its log.

Every copy refuses oversized requests and runs checks a few at a time: checking is work for the processor, and Python threads doing
it together are slower than taking turns. A hosted copy (REDLINE_HOSTED=1) also limits how much one address may ask for. Addresses
are kept in memory only, for a minute. Behind a proxy, FORWARDED_ALLOW_IPS must name it, or all visitors count as one (docs/DEPLOY.md).
"""
import asyncio
import ipaddress
import json
import logging
import time
from collections import defaultdict, deque

MAX_FORM = 22 * 1024 * 1024   # a proof record and the brief it is about, 10 MB each
MAX_BODY = 3 * 1024 * 1024    # JSON: 200,000 characters, escaped
AT_ONCE = 2                   # checks running in one process
WAITING = 20                  # checks waiting for their turn in one process
PER_ADDRESS = 3               # checks one address may have running or waiting, on a hosted copy
WINDOW = 60
POSTS, GETS = 60, 300         # requests one address may make in WINDOW seconds, on a hosted copy


def address(scope):
    """Who is asking: the address, or for IPv6 the network, since one visitor holds a whole /64."""
    host = (scope.get("client") or ("unknown",))[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.version == 6 and not ip.ipv4_mapped:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)




class Guard:
    def __init__(self, app, hosted=False):
        self.app, self.hosted = app, hosted
        self.turn = asyncio.Semaphore(AT_ONCE)
        self.pending, self.busy = 0, defaultdict(int)
        self.seen, self.swept = {}, 0.0

    def _over_rate(self, who, kind, limit):
        now = time.monotonic()
        if now - self.swept > WINDOW:  # forget addresses that have gone quiet
            self.seen = {k: v for k, v in self.seen.items() if v and v[-1] > now - WINDOW}
            self.swept = now
        times = self.seen.setdefault((who, kind), deque())
        while times and times[0] <= now - WINDOW:
            times.popleft()
        if len(times) >= limit:
            return True
        times.append(now)
        return False

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(("/api/", "/mcp", "/healthz")):
            return await self.app(scope, receive, send)
        post, who = scope["method"] == "POST", address(scope)
        if self.hosted and self._over_rate(who, post, POSTS if post else GETS):
            return await _refuse(send, 429, "Too many requests from your address. Wait a minute and try again.", WINDOW)
        if not post:
            return await self.app(scope, receive, send)

        headers = dict(scope["headers"])
        form = headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data")
        limit = MAX_FORM if form else MAX_BODY
        too_large = f"The request is over the {limit // 1024 // 1024} MB limit."
        length = headers.get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            return await _refuse(send, 413, too_large)
        if self.hosted and self.busy.get(who, 0) >= PER_ADDRESS:
            return await _refuse(send, 429, "Your earlier checks are still running. Try again when they finish.", 10)
        if self.pending >= AT_ONCE + WAITING:
            return await _refuse(send, 503, "Redline is busy. Try again in a moment.", 10)

        self.pending += 1
        self.busy[who] += 1
        try:
            # The whole request is read before it takes a turn, so a slow sender holds nobody up.
            body, size = [], 0
            while True:
                message = await receive()
                if message["type"] != "http.request":
                    return  # the sender left
                size += len(message.get("body", b""))
                if size > limit:
                    return await _refuse(send, 413, too_large)
                body.append(message)
                if not message.get("more_body"):
                    break
            body.reverse()

            async def replay():
                return body.pop() if body else await receive()

            async with self.turn:
                await self.app(scope, replay, send)
        finally:
            self.pending -= 1
            self.busy[who] -= 1
            if not self.busy[who]:
                del self.busy[who]


async def _refuse(send, status, detail, retry=None):
    headers = [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]
    if retry:
        headers.append((b"retry-after", str(retry).encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": json.dumps({"detail": detail}).encode()})


class _PathOnly(logging.Filter):
    """uvicorn logs the whole address, and GET /api/authority?q=... carries what the lawyer is researching."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, *rest = record.args
            record.args = (client, method, str(path).split("?")[0], *rest)
        return True


def keep_queries_out_of_the_log():
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _PathOnly) for f in log.filters):
        log.addFilter(_PathOnly())
