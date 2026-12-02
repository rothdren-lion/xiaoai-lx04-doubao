"""Token-guarded HTTP face of the music library.

Only this port knows the storage path; the speaker just plays a URL.
"""
import asyncio
import json
import os
import threading
import time

import device
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

PORT = 18880
CHUNK = 65536
DASH_TTL = 15.0
_dash = {'at': 0.0, 'items': []}
SHORT = (('PV总功率', '光伏'), ('日发电量', '今日发电'), ('总发电量', '累计'),
         ('电池电量', '电池'), ('负载功率', '负载'), ('电池功率', '充电'), ('今日收益', '收益'))


_loop = None
_timers = set()


def background_loop():
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_loop.run_forever, name='act-loop', daemon=True).start()
    return _loop


def dashboard():
    """A few readings for the idle screen; cached so the panel can poll freely."""
    now = time.time()
    if now - _dash['at'] < DASH_TTL and _dash['items']:
        return _dash['items']
    import ha
    items = []
    seen = set()
    for row in ha.readings(8):
        label, _, value = str(row).partition('=')
        short = next((name for key, name in SHORT if key in label), label)
        if short in seen:
            continue
        seen.add(short)
        items.append({'label': short, 'value': value})
        if len(items) >= 6:
            break
    _dash.update(at=now, items=items)
    return items


class LibraryServer:
    def __init__(self, library, token, host='0.0.0.0', port=PORT):
        self.library = library
        self.token = token
        handler = type('Handler', (Handler,), {'library': library, 'token': token})
        self.httpd = ThreadingHTTPServer((host, port), handler)

    def start(self):
        thread = threading.Thread(target=self.httpd.serve_forever, name='music-http', daemon=True)
        thread.start()
        return self


class Handler(BaseHTTPRequestHandler):
    library = None
    token = ''
    server_version = 'lx04-music/1'

    def log_message(self, *args):
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        if self.token and query.get('token') != self.token:
            return self._json({'ok': False, 'error': 'forbidden'}, 403)
        try:
            if parsed.path == '/dash':
                return self._json({'ok': True, 'items': dashboard()})
            if parsed.path == '/act':
                return self._act(query.get('text', ''))
            if parsed.path == '/music/health':
                return self._json({'ok': True, 'library': self.library.stats()})
            if parsed.path == '/music/index':
                return self._json({'ok': True, **self.library.stats()})
            if parsed.path == '/music/rescan':
                return self._json({'ok': True, **self.library.scan()})
            if parsed.path == '/music/search':
                hits = self.library.search(query.get('q', ''), int(query.get('limit') or 20))
                return self._json({'ok': True, 'count': len(hits),
                                   'tracks': [self.library.public(e) for e in hits]})
            if parsed.path == '/music/play':
                return self._play(query)
            if parsed.path == '/music/stream':
                return self._stream(query)
            return self._json({'ok': False, 'error': 'unknown action'}, 404)
        except Exception as exc:
            return self._json({'ok': False, 'error': type(exc).__name__, 'detail': str(exc)[:200]}, 500)

    def _act(self, text):
        """Same dispatch as a spoken turn; used by tests and Home Assistant."""
        import actions
        if not device.BASE:
            device.configure(os.environ.get('DEVICE_IP', ''), self.token)
        report = {}
        future = asyncio.run_coroutine_threadsafe(actions.handle(text, report, _timers), background_loop())
        try:
            kind = future.result(20)
        except Exception as exc:
            return self._json({'ok': False, 'error': type(exc).__name__, 'detail': str(exc)[:200]}, 500)
        return self._json({'ok': True, 'kind': kind, 'report': report})

    def _play(self, query):
        track_id = query.get('id')
        if track_id:
            entry = self.library.get(track_id)
            if not entry:
                return self._json({'ok': False, 'error': 'no such track'}, 404)
            queue = [entry]
            position = 0
        else:
            hits = self.library.search(query.get('q', ''), int(query.get('limit') or 20))
            if not hits:
                return self._json({'ok': False, 'error': 'empty library' if not self.library.entries else 'no match'}, 404)
            queue, position = hits, 0
        offset = query.get('offset')
        if offset is not None:
            position = int(offset) % len(queue)
        try:
            _, kind = self.library.source(queue[position])
        except Exception as exc:
            return self._json({'ok': False, 'error': 'convert failed', 'detail': str(exc)[:200]}, 500)
        base = self._base()
        tracks = []
        for entry in queue:
            item = self.library.public(entry)
            item['url'] = base + '/music/stream?id=' + entry['id'] + '&token=' + self.token
            tracks.append(item)
        return self._json({'ok': True, 'index': position, 'content_type': kind,
                           'queue': tracks[:60]})

    def _base(self):
        host = self.headers.get('Host') or ''
        return 'http://' + host

    def _stream(self, query):
        entry = self.library.get(query.get('id'))
        if not entry:
            return self._json({'ok': False, 'error': 'no such track'}, 404)
        path, kind = self.library.source(entry)
        total = os.path.getsize(path)
        start, end = 0, total - 1
        header = self.headers.get('Range')
        if header and header.startswith('bytes='):
            span = header[6:].split(',')[0].strip()
            first, _, last = span.partition('-')
            if first:
                start = int(first)
            if last:
                end = min(int(last), total - 1)
            if start > end:
                return self._json({'ok': False, 'error': 'bad range'}, 416)
        length = end - start + 1
        self.send_response(206 if header else 200)
        self.send_header('Content-Type', kind)
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(length))
        if header:
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, total))
        self.end_headers()
        with open(path, 'rb') as source:
            source.seek(start)
            left = length
            while left > 0:
                block = source.read(min(CHUNK, left))
                if not block:
                    break
                try:
                    self.wfile.write(block)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(block)

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
