"""Bounded local control protocol. No arbitrary commands or Python dispatch."""
import base64
import ipaddress
import json
import re
import struct

MAX_BODY = 1024 * 1024
MAX_REQUEST = 2 * 1024 * 1024
MAX_FRAME = 128 * 1024
SOCKET_PATH = '/run/selfhost-nas-control/control.sock'
HEADERS = {'host', 'origin', 'cookie', 'x-requested-with', 'content-type',
           'x-forwarded-for', 'x-real-ip', 'range', 'if-range', 'if-none-match', 'if-modified-since'}


class ProtocolError(ValueError):
    pass


def encode(value):
    data = json.dumps(value, separators=(',', ':'), ensure_ascii=True).encode()
    return struct.pack('!I', len(data)) + data


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError('Duplicate protocol field')
        result[key] = value
    return result


async def read_frame(reader, maximum):
    length = struct.unpack('!I', await reader.readexactly(4))[0]
    if not 0 < length <= maximum:
        raise ProtocolError('Control frame exceeds its size limit')
    return json.loads(await reader.readexactly(length), object_pairs_hook=unique_object)


def decode_request(value):
    if not isinstance(value, dict) or set(value) != {'v', 'method', 'path', 'query', 'headers', 'body', 'client'} or value['v'] != 1:
        raise ProtocolError('Unsupported control request')
    method, path = value['method'], value['path']
    if method not in ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'):
        raise ProtocolError('Unsupported control method')
    if not isinstance(path, str) or not path.startswith('/api/') or len(path) > 4096 or any(ord(c) < 32 for c in path):
        raise ProtocolError('Unsupported control path')
    body = base64.b64decode(value['body'], validate=True)
    query = base64.b64decode(value['query'], validate=True)
    if len(body) > MAX_BODY or len(query) > 8192:
        raise ProtocolError('Control request exceeds its size limit')
    if not isinstance(value['headers'], list) or len(value['headers']) > 32:
        raise ProtocolError('Invalid control headers')
    headers, seen, size = [], set(), 0
    for pair in value['headers']:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) for p in pair):
            raise ProtocolError('Invalid control header')
        name, raw = pair
        if name not in HEADERS or name in seen or re.search(r'[\x00-\x1f\x7f]', raw):
            raise ProtocolError('Unsupported or duplicate control header')
        seen.add(name)
        size += len(name) + len(raw)
        headers.append((name.encode('ascii'), raw.encode('latin1')))
    if size > 16384 or 'host' not in seen:
        raise ProtocolError('Invalid control header size or host')
    client = str(ipaddress.ip_address(value['client']))
    return {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'},
            'http_version': '1.1', 'method': method, 'scheme': 'http', 'path': path,
            'raw_path': path.encode('utf-8'), 'query_string': query, 'headers': headers,
            'client': (client, 0), 'server': ('127.0.0.1', 8090), 'root_path': '', 'extensions': {}}, body
