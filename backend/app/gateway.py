"""Unprivileged HTTP/SPA gateway. No config, session secret or Docker access."""
import asyncio
import base64
import os
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from .control_protocol import HEADERS, MAX_BODY, MAX_FRAME, SOCKET_PATH, ProtocolError, encode, read_frame


async def static(request):
    root = Path(os.environ.get('SELFHOST_NAS_DIST', str(Path(__file__).resolve().parents[2] / 'frontend/dist'))).resolve()
    relative = request.path_params.get('path', '').lstrip('/')
    if relative == 'files' or relative.startswith('files/'):
        return JSONResponse({'detail': 'Not found'}, status_code=404)
    candidate = (root / relative).resolve()
    path = candidate if candidate.is_relative_to(root) and candidate.is_file() else root / 'index.html'
    if not path.is_file():
        return JSONResponse({'detail': 'Frontend bundle not built'}, status_code=404)
    return FileResponse(path, headers={'Cache-Control': 'public, max-age=31536000, immutable' if relative.startswith(('assets/', 'fonts/')) else 'no-cache, must-revalidate',
                                       'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'same-origin'})


static_app = Starlette(routes=[Route('/{path:path}', static)])


async def app(scope, receive, send):
    if scope['type'] != 'http' or not (scope['path'] == '/api' or scope['path'].startswith('/api/')):
        return await static_app(scope, receive, send)
    writer, started = None, False
    try:
        if sum(len(k)+len(v) for k,v in scope['headers']) > 16384 or len(scope['query_string']) > 8192 or len(scope['path']) > 4096:
            return await JSONResponse({'detail': 'Request metadata too large'}, status_code=413)(scope, receive, send)
        body = bytearray()
        async with asyncio.timeout(30):
            while True:
                message = await receive()
                if message['type'] == 'http.disconnect':
                    return
                body.extend(message.get('body', b''))
                if len(body) > MAX_BODY:
                    return await JSONResponse({'detail': 'Request too large'}, status_code=413)(scope, receive, send)
                if not message.get('more_body', False):
                    break
        headers = [[k.decode('latin1').lower(), v.decode('latin1')] for k, v in scope['headers'] if k.decode('latin1').lower() in HEADERS]
        value = {'v': 1, 'method': scope['method'], 'path': scope['path'], 'query': base64.b64encode(scope['query_string']).decode(),
                 'headers': headers, 'body': base64.b64encode(body).decode(), 'client': scope['client'][0]}
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(SOCKET_PATH, limit=MAX_FRAME+4), timeout=3)
        writer.write(encode(value))
        await writer.drain()
        async with asyncio.timeout(3600):
            while True:
                frame = await read_frame(reader, MAX_FRAME)
                if frame['type'] == 'start' and not started:
                    await send({'type': 'http.response.start', 'status': frame['status'],
                                'headers': [(k.encode('latin1'), v.encode('latin1')) for k, v in frame['headers']]})
                    started = True
                elif frame['type'] == 'body' and started:
                    await send({'type': 'http.response.body', 'body': base64.b64decode(frame['body'], validate=True), 'more_body': frame['more']})
                    if not frame['more']:
                        break
                else:
                    raise ProtocolError('Invalid control response sequence')
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ProtocolError, ValueError, KeyError, TypeError):
        if started:
            raise RuntimeError('Administrative response interrupted') from None
        await JSONResponse({'code': 'administrative_service_unavailable', 'detail': 'Administrative service is unavailable; no action was confirmed.'}, status_code=503)(scope, receive, send)
    finally:
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
