"""Home Assistant REST control kept on the host side; token never reaches the speaker."""
import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SECRETS = ROOT / '.secrets'
TIMEOUT = 4.0

# Entity attributes that are device settings, not things a person asks to switch.
NOISE = ('指示灯', '提示音', '物理控制锁', '时间水印', '移动追踪', '移动侦测', '微光全彩', '宽动态',
         '摄像机', 'WiFi管理', '访客WiFi', '睡眠模式', '漏电保护', '显示屏', '消音', '自检',
         '左右摆风', 'RawLog', 'CRC', 'BMS', 'MOS', 'Balancer', '预留', 'Fan Control', 'Heater',
         'Swing', 'Alarm', 'Switch Status', 'Play Control', 'Camera')


def config():
    return json.loads((SECRETS / 'ha.json').read_text())


def aliases():
    path = SECRETS / 'ha-aliases.json'
    return json.loads(path.read_text()) if path.exists() else {}


def _request(path, method='GET', body=None):
    conf = config()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(conf['base'].rstrip('/') + path, data=data, method=method,
                                headers={'Authorization': 'Bearer ' + conf['token'],
                                         'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        raw = response.read()
    return json.loads(raw) if raw else None


def states():
    return _request('/api/states')


def normalize(name):
    return ''.join(ch for ch in str(name).lower()
                   if ch not in ' \t-_·.,，。、!！?？"\'()（）[]【】')


def call(domain, service, entity_id, extra=None):
    body = {'entity_id': entity_id}
    body.update(extra or {})
    return _request(f'/api/services/{domain}/{service}', 'POST', body)


SCENE_DOMAINS = ('script', 'scene')


def scenes(states_list=None):
    """Spoken phrase -> (entity_id, domain) for HA scripts and scenes."""
    states_list = states() if states_list is None else states_list
    table = {}
    for entity in states_list:
        entity_id = entity['entity_id']
        domain = entity_id.split('.')[0]
        if domain not in SCENE_DOMAINS:
            continue
        friendly = (entity.get('attributes') or {}).get('friendly_name') or entity_id.split('.', 1)[1]
        key = normalize(friendly)
        if key:
            table[key] = (entity_id, domain)
    return table


def run_scene(entity_id):
    domain = entity_id.split('.')[0]
    if domain not in SCENE_DOMAINS:
        raise ValueError('not a scene: ' + entity_id)
    return call(domain, 'turn_on', entity_id)


def index(states_list=None):
    """Spoken name -> (entity_id, domain, state), curated aliases first."""
    states_list = states() if states_list is None else states_list
    live = {entity['entity_id']: entity.get('state') for entity in states_list}
    table = {}
    for name, entity_id in aliases().items():
        table[normalize(name)] = (entity_id, entity_id.split('.')[0], live.get(entity_id))
    for entity in states_list:
        entity_id = entity['entity_id']
        domain = entity_id.split('.')[0]
        if domain not in ('light', 'switch', 'fan', 'climate', 'media_player', 'remote'):
            continue
        friendly = entity.get('attributes', {}).get('friendly_name') or ''
        if any(word in friendly for word in NOISE) and normalize(friendly) not in table:
            continue
        key = normalize(friendly)
        if not key or key in table:
            continue
        table[key] = (entity_id, domain, entity.get('state'))
    return table


# Sensors worth putting in front of the model: home energy first, then climate.
READ_PRIORITY = ('PV总功率', '日发电量', '总发电量', '电池电量', '负载功率', '电池功率',
                 '电网功率', '今日收益', '电池电压', '负载率')
READ_CLIMATE = ('温度', '湿度')


def readings(limit=12, states_list=None):
    """Readable sensor lines ('名称=值 单位') for the spoken prompt."""
    states_list = states() if states_list is None else states_list
    priority, climate = [], []
    for entity in states_list:
        entity_id = entity['entity_id']
        if entity_id.split('.')[0] != 'sensor':
            continue
        state = entity.get('state')
        if state in (None, 'unavailable', 'unknown', '0'):
            continue
        attrs = entity.get('attributes', {})
        name = attrs.get('friendly_name') or ''
        if not name or any(word in name for word in NOISE):
            continue
        unit = attrs.get('unit_of_measurement') or ''
        value = f'{state}{unit}'
        if any(key in name for key in READ_PRIORITY):
            rank = READ_PRIORITY.index(next(k for k in READ_PRIORITY if k in name))
            # Phone/watch batteries share the friendly name with the real pack; keep the pack.
            if '电池电量' in name and 'dessmonitor' not in entity_id and name != '电池电量':
                continue
            priority.append((rank, name, value))
        elif any(key in name for key in READ_CLIMATE) and unit in ('°C', '%', '℃'):
            climate.append((name, value))
        elif 'dessmonitor' in entity_id and unit:
            # Inverter telemetry beyond the curated names: totals, per-string PV, mains.
            if 'raw' in entity_id or 'gd_' in entity_id:
                continue
            priority.append((90, name, value))
    priority.sort(key=lambda row: row[0])
    rows, seen = [], set()
    flat = [(row[1], row[2]) for row in priority] + climate
    for name, value in flat:
        if name in seen or len(rows) >= limit:
            continue
        seen.add(name)
        rows.append(f'{name}={value}')
    return rows


def snapshot(limit=8):
    """Short readable state list for the spoken session prompt."""
    rows = []
    for name, (entity_id, _, state) in index().items():
        if state in (None, 'unavailable', 'unknown'):
            continue
        rows.append(f"{name}={state}")
        if len(rows) >= limit:
            break
    return rows


if __name__ == '__main__':
    for row in snapshot():
        print(row)
