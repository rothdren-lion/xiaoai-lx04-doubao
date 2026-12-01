"""Doubao Seeduplex session setup. Keys stay in host-side private files."""
import asyncio
import json
import os
from pathlib import Path
import stat
import time

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

import ha

ROOT = Path(__file__).resolve().parent
ENDPOINT = 'wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue'


def read_key():
    path = ROOT / '.secrets/volc-api-key'
    if stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise RuntimeError('Key file must have permission 0600')
    value = path.read_text().strip()
    if not value or any(c.isspace() for c in value):
        raise RuntimeError('Key file is empty or malformed')
    return value


BASE_INSTRUCTIONS = '你是豆包，请用中文自然、简短地回答，每次一到三句话。'


_SNAPSHOT_TTL = 30.0
_snapshot = {'rows': [], 'at': 0.0}
_readings = {'rows': [], 'at': 0.0}


def _rows():
    """Home state on a short TTL: a session start must not wait for HA."""
    now = time.monotonic()
    if now - _snapshot['at'] > _SNAPSHOT_TTL:
        try:
            import ha
            _snapshot['rows'] = ha.snapshot(8)
        except Exception:
            _snapshot['rows'] = []
        _snapshot['at'] = now
    return _snapshot['rows']


def _sensor_rows(ttl=60.0):
    """Live sensor readings on a short TTL; never on the critical path twice."""
    now = time.monotonic()
    if now - _readings['at'] > ttl:
        try:
            _readings['rows'] = ha.readings(20)
        except Exception:
            _readings['rows'] = []
        _readings['at'] = now
    return _readings['rows']


def instructions():
    """Spoken persona plus live home state; failures must never block a session."""
    parts = [BASE_INSTRUCTIONS]
    try:
        rows = _rows()
        if rows:
            names = '、'.join(name for name, _ in (row.split('=') for row in rows))
            parts.append(f'你可以直接控制家里的设备：{names}。用户说要开或关某个设备时，你只回一句"好的"，'
                         f'执行由系统完成，不要说自己没有权限、不要报设备编号。')
            parts.append('设备当前状态：' + '，'.join(rows) + '。')
    except Exception:
        pass
    try:
        values = _sensor_rows()
        if values:
            parts.append('你也能直接读家里的实时数据，用户问起就用这些数字回答，不要说自己看不到：'
                         + '，'.join(values) + '。')
    except Exception:
        pass
    return ''.join(parts)


def session_create():
    return {'type': 'session.create', 'session': {
        'model': '1.2.6.1',
        'instructions': instructions(),
        'audio': {'input': {'format': {'type': 'pcm', 'rate': 16000}},
                  'output': {'format': {'type': 'pcm', 'rate': 24000},
                             'voice': 'zh_female_vv_jupiter_bigtts'}}}}


def connection():
    return connect(ENDPOINT, additional_headers={'X-Api-Key': read_key()},
                   proxy=None, compression=None, open_timeout=12,
                   close_timeout=3, max_size=2 * 1024 * 1024, max_queue=16)


async def check():
    report = {'endpoint': ENDPOINT, 'audio_uploaded': False, 'session_created': False}
    try:
        async with asyncio.timeout(20):
            async with connection() as ws:
                report['websocket_authenticated'] = True
                await ws.send(json.dumps(session_create(), ensure_ascii=False))
                while True:
                    event = json.loads(await asyncio.wait_for(ws.recv(), 8))
                    kind = event.get('type')
                    if kind == 'error':
                        detail = event.get('error') or event
                        report['error_code'] = detail.get('code') if isinstance(detail, dict) else None
                        # Redact the credential even if an upstream message repeats it.
                        report['error_message'] = str(detail.get('message', '') if isinstance(detail, dict) else detail).replace(read_key(), '[redacted]')[:400]
                        break
                    if kind == 'session.created':
                        report['session_created'] = True
                        await ws.send(json.dumps({'type': 'session.close'}))
                    if kind == 'session.closed':
                        report['session_closed_cleanly'] = True
                        break
    except InvalidStatus as exc:
        report['http_status'] = exc.response.status_code
        report['exception_type'] = type(exc).__name__
        body = bytes(exc.response.body).decode('utf-8', errors='replace')
        report['response_detail'] = body.replace(read_key(), '[redacted]')[:700]
    except Exception as exc:
        report['exception_type'] = type(exc).__name__
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    asyncio.run(check())
