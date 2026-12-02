"""Drive the speaker's own control port from the relay."""
import json
import urllib.parse
import urllib.request

BASE = ''
TOKEN = ''


def configure(ip, token, port=18879):
    global BASE, TOKEN
    BASE = 'http://%s:%d' % (ip, port)
    TOKEN = token


def call(path, **params):
    if not BASE:
        return {'ok': False, 'error': 'not configured'}
    params['token'] = TOKEN
    url = BASE + path + '?' + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return json.loads(response.read().decode('utf-8'))
    except Exception as exc:
        return {'ok': False, 'error': type(exc).__name__}


def music(action):
    kind = action.get('action')
    if kind == 'play':
        params = {'q': action.get('query') or ''}
        if action.get('id'):
            return call('/music/play', id=action['id'])
        return call('/music/play', **params)
    if kind == 'next':
        return call('/music/next')
    if kind == 'prev':
        return call('/music/prev')
    if kind == 'pause':
        return call('/music/pause')
    if kind == 'resume':
        return call('/music/resume')
    if kind == 'stop':
        return call('/music/stop')
    return {'ok': False, 'error': 'unsupported music action'}


def notify(text):
    """Show a banner on the speaker and beep; used by timers."""
    return call('/notify', text=text)


def mute_before_speech():
    """Music and the assistant share one speaker; pause music on wake."""
    return call('/music/pause')
