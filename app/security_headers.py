"""The browser's security headers on every response, the owner's and the public view's (docs/DESIGN-public-view.md), found missing by
the ZAP baseline scan in CI's service job (docs/AUDIT-test-lattice.md, Gate 2).

The page is the engine's own files only (web/: its scripts, styles, fonts, three.js vendored), so the policy allows nothing else: no
inline or third-party script, no eval and no inline style (the page sets a bar's width through the CSSOM, which a policy allows); images
may be data: or blob: URLs (the scene's textures). Framing is the page's own (SAMEORIGIN): a page on another host that wants to show it
would need this widened. A response that sets one of these itself (a drawing's stricter policy) keeps its own. No
Cross-Origin-Opener-Policy: a browser ignores it on a plain-HTTP origin and says so as a console error (the browser test caught that,
2026-12-05), and the page opens no windows; a proxy that serves it over HTTPS may add it.

A plain ASGI middleware: the headers are added as a response starts, so a stream (/stream, SSE) is never buffered."""

CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
))

HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",                 # frame-ancestors, for browsers that predate it
    "referrer-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "cross-origin-resource-policy": "same-site",     # a drawing may still be shown by a page on a sibling host
}


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                have = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k.encode(), v.encode()) for k, v in HEADERS.items() if k.encode() not in have]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, with_headers)
