"""Privileged application worker: local credential-checked socket, no HTTP listener.

The existing typed API/authentication checks remain inside the trust boundary.
This isolates network parsing; it is not yet a minimal command-level helper.
"""
import asyncio
import base64
import logging
import os
import socket
import stat
import struct
from pathlib import Path

from .control_protocol import MAX_REQUEST, SOCKET_PATH, ProtocolError, decode_request, encode, read_frame


class ControlWorker:
    def __init__(self, app, peer_uid):
        self.app, self.peer_uid = app, peer_uid
        self.slots = asyncio.Semaphore(16)
        from .routers import auth, backups, notifications, operations, services, settings, shares, storage, system, wizard
        self.routes = list(app.routes)
        for module in (auth, backups, notifications, operations, services, settings, shares, storage, system, wizard):
            self.routes.extend(module.router.routes)

    async def connection(self, reader, writer):
        acquired, started = False, False
        try:
            peer = writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            _, uid, _ = struct.unpack('3i', peer)
            if uid != self.peer_uid:
                raise ProtocolError('Control peer is not authorized')
            await asyncio.wait_for(self.slots.acquire(), timeout=1)
            acquired = True
            value = await asyncio.wait_for(read_frame(reader, MAX_REQUEST), timeout=5)
            scope, body = decode_request(value)
            # Only registered API routes are reachable. SPA/file fallback and
            # arbitrary method/module/command dispatch are never exposed.
            if not any(getattr(route, 'path', '').startswith('/api/') and
                       route.path_regex.fullmatch(scope['path']) and
                       scope['method'] in (getattr(route, 'methods', None) or ())
                       for route in self.routes):
                writer.write(encode({'type': 'start', 'status': 404, 'headers': []}))
                writer.write(encode({'type': 'body', 'body': '', 'more': False}))
                await writer.drain()
                return
            received = False
            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {'type': 'http.request', 'body': body, 'more_body': False}
                await reader.read(1)
                return {'type': 'http.disconnect'}
            async def send(message):
                nonlocal started
                if message['type'] == 'http.response.start':
                    started = True
                    writer.write(encode({'type': 'start', 'status': message['status'],
                                         'headers': [[k.decode('latin1'), v.decode('latin1')] for k, v in message.get('headers', [])]}))
                    await writer.drain()
                elif message['type'] == 'http.response.body':
                    data = message.get('body', b'')
                    chunks = [data[i:i+65536] for i in range(0, len(data), 65536)] or [b'']
                    for index, chunk in enumerate(chunks):
                        writer.write(encode({'type': 'body', 'body': base64.b64encode(chunk).decode(),
                                             'more': index < len(chunks)-1 or message.get('more_body', False)}))
                        await writer.drain()
            await self.app(scope, receive, send)
        except (ProtocolError, ValueError, TypeError, KeyError, UnicodeError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            if not started:
                writer.write(encode({'type': 'start', 'status': 400, 'headers': []}))
                writer.write(encode({'type': 'body', 'body': '', 'more': False}))
                try:
                    await writer.drain()
                except OSError:
                    pass
        except (ConnectionError, OSError):
            pass
        except Exception:
            logging.getLogger(__name__).exception('Local control operation failed')
        finally:
            if acquired:
                self.slots.release()
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def main():
    import pwd
    if os.geteuid() != 0:
        raise RuntimeError('The local administrative worker requires root')
    peer_uid = pwd.getpwnam('nas-web').pw_uid
    if peer_uid == 0:
        raise RuntimeError('The network gateway must use a dedicated non-root account')
    from .main import app
    path = Path(SOCKET_PATH)
    if path.parent.stat().st_uid != 0 or path.parent.stat().st_mode & 0o022:
        raise RuntimeError('Control socket directory must be root-owned and not writable by clients')
    if path.exists() or path.is_symlink():
        if not stat.S_ISSOCK(path.lstat().st_mode) or path.lstat().st_uid != 0:
            raise RuntimeError('Unexpected control socket path; refusing replacement')
        path.unlink()
    worker = ControlWorker(app, peer_uid)
    async with app.router.lifespan_context(app):
        server = await asyncio.start_unix_server(worker.connection, path=str(path), limit=MAX_REQUEST+4)
        os.chmod(path, 0o660)
        async with server:
            await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
