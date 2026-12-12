"""Bound JSON/stream requests before model parsing without buffering the whole body."""
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

MAX_BODY_BYTES = 2 * 1024 * 1024


class BodyLimit:
    def __init__(self, app, max_bytes=MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = {key.lower(): value for key, value in scope.get('headers', [])}
        length = headers.get(b'content-length')
        if length is not None:
            try:
                count = int(length)
                if count < 0:
                    raise ValueError()
            except ValueError:
                return await JSONResponse({'detail': '请求长度无效'}, status_code=400)(scope, receive, send)
            if count > self.max_bytes:
                return await JSONResponse({'detail': '请求内容过大'}, status_code=413)(scope, receive, send)
        received = 0
        started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message['type'] == 'http.request':
                received += len(message.get('body', b''))
                if received > self.max_bytes:
                    raise HTTPException(413, '请求内容过大')
            return message

        async def observed_send(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, observed_send)
        except HTTPException as error:
            if error.status_code != 413 or started:
                raise
            await JSONResponse({'detail': '请求内容过大'}, status_code=413)(scope, receive, send)
