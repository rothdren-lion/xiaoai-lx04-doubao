"""Turn a spoken Chinese utterance into a Home Assistant action."""
import re

ON = ('打开', '开启', '启动', '开一下', '开开', '开')
OFF = ('关闭', '关掉', '关上', '关一下', '停止', '停掉', '灭掉', '关')
STRONG = ('打开', '开启', '启动', '关闭', '关掉', '关上', '停止', '停掉', '灭掉')
ASK = ('吗', '呢', '状态', '怎么样', '多少', '几度', '开没开', '开着没')
PUNCT = '，。、！？,.!? \t'


MUSIC_STOP = ('停止播放', '别放了', '不要放了', '别唱了', '关掉音乐', '关闭音乐', '关了音乐', '退出音乐')
MUSIC_PAUSE = ('暂停', '停一下')
MUSIC_RESUME = ('继续播放', '接着放', '继续放', '继续听')
MUSIC_NEXT = ('下一首', '下一曲', '下一个', '换一首', '换一个', '换歌', '换首')
MUSIC_PREV = ('上一首', '上一曲', '前一首')
MUSIC_PLAY = ('播放', '放一首', '放首歌', '放个歌', '来一首', '来点', '来首', '放点', '我想听', '我要听', '想听', '听一首', '听点', '放个', '放首歌', '放', '听')
MUSIC_CUT = ('给我', '帮我', '请', '播放一首', '播放', '放一首歌', '放一首', '放首歌', '放个歌', '来一首歌', '来一首', '来首', '来点', '放点', '我想听', '我要听', '想听', '听一首', '听点', '放个', '放', '听', '一首', '点', '首', '歌曲', '音乐', '的歌')


def normalize(text):
    return ''.join(ch for ch in str(text).lower() if ch not in PUNCT)


def parse_music(text):
    """Return a music action or None. Callers try device targets first."""
    clean = str(text or '').strip()
    if not clean:
        return None
    for word in MUSIC_STOP:
        if word in clean:
            return {'kind': 'music', 'action': 'stop'}
    for word in MUSIC_PAUSE:
        if word in clean:
            return {'kind': 'music', 'action': 'pause'}
    for word in MUSIC_RESUME:
        if word in clean:
            return {'kind': 'music', 'action': 'resume'}
    for word in MUSIC_NEXT:
        if word in clean:
            return {'kind': 'music', 'action': 'next'}
    for word in MUSIC_PREV:
        if word in clean:
            return {'kind': 'music', 'action': 'prev'}
    for word in MUSIC_PLAY:
        if len(word) == 1 and len(clean) > 10:
            continue
        if word in clean:
            return {'kind': 'music', 'action': 'play', 'query': _music_query(clean)}
    return None


def _music_query(text):
    query = text
    for word in sorted(MUSIC_CUT, key=len, reverse=True):
        query = query.replace(word, ' ')
    words = [part for part in query.split() if part]
    return ''.join(words)[:40]


def _number(text):
    match = re.search(r'(\d+)', text)
    return int(match.group(1)) if match else None


def _verb(text):
    for word in OFF:
        if word in text:
            return 'turn_off'
    for word in ON:
        if word in text:
            return 'turn_on'
    return None


def _target(text, table):
    hits = [key for key in table if key and key in text]
    return max(hits, key=len) if hits else None


def parse(text, table):
    """Return an action dict or None. Never mutates state."""
    clean = normalize(text)
    if not clean:
        return None
    target = _target(clean, table)
    verb = _verb(clean)
    asking = any(word in clean for word in ASK)
    if '音量' in clean and _number(clean) is not None:
        return {'kind': 'volume', 'level': _number(clean), 'target': target}
    if '亮度' in clean and _number(clean) is not None:
        return {'kind': 'brightness', 'level': _number(clean), 'target': target}
    if '温度' in clean and _number(clean) is not None:
        return {'kind': 'setpoint', 'value': _number(clean), 'target': target}
    if target is None:
        return None
    if asking and not any(word in clean for word in STRONG):
        return {'kind': 'query', 'target': target}
    if verb is None:
        return None
    return {'kind': 'toggle', 'service': verb, 'target': target}


def describe(action, table):
    if not action:
        return '不执行'
    entity_id, _, state = table.get(action.get('target') or '', ('', '', None))
    if action['kind'] == 'query':
        return f'{entity_id}={state}'
    if action['kind'] == 'toggle':
        return f'{action["service"]} {entity_id}'
    if action['kind'] == 'brightness':
        return f'亮度 {action["level"]} -> {entity_id}'
    if action['kind'] == 'volume':
        return f'音量 {action["level"]} -> {action.get("target") or "本机"}'
    return f'温度 {action["value"]} -> {entity_id}'


def run(text, table, call):
    """Execute a parsed action through call(domain, service, entity_id, extra)."""
    action = parse(text, table)
    if action is None:
        return None
    entity_id, domain, _ = table.get(action.get('target') or '', ('', '', None))
    if action['kind'] == 'query':
        return {'action': 'query', 'entity_id': entity_id, 'state': _live_state(entity_id, table)}
    if action['kind'] == 'toggle' and entity_id:
        call(domain, action['service'], entity_id, None)
        return {'action': action['service'], 'entity_id': entity_id}
    if action['kind'] == 'brightness' and domain == 'light':
        call('light', 'turn_on', entity_id, {'brightness_pct': action['level']})
        return {'action': 'brightness_pct', 'entity_id': entity_id, 'value': action['level']}
    if action['kind'] == 'volume' and domain == 'media_player':
        call('media_player', 'volume_set', entity_id, {'volume_level': action['level'] / 100})
        return {'action': 'volume_set', 'entity_id': entity_id, 'value': action['level']}
    if action['kind'] == 'setpoint' and domain == 'climate':
        call('climate', 'set_temperature', entity_id, {'temperature': action['value']})
        return {'action': 'set_temperature', 'entity_id': entity_id, 'value': action['value']}
    return {'action': 'unsupported', 'detail': action}


def _live_state(entity_id, table):
    for key, value in table.items():
        if value[0] == entity_id:
            return value[2]
    return None
