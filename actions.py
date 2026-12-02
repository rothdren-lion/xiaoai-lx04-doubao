"""One transcript in, one action out: timers, scenes, devices, then music.

Kept outside relay.py so the same path can be exercised over HTTP.
"""
import asyncio

import device
from assist import parse, parse_music, parse_scene, parse_timer, run as run_action


def _tables():
    try:
        import ha
        return ha.index(), ha.scenes()
    except Exception:
        return None, None


async def fire_timer(action, report):
    await asyncio.sleep(action['minutes'] * 60)
    text = action.get('text') or '时间到了'
    for attempt in range(3):
        try:
            result = await asyncio.to_thread(device.notify, '提醒：' + text)
        except Exception as exc:
            result = {'ok': False, 'error': type(exc).__name__}
        if result.get('ok'):
            report.setdefault('timers_fired', []).append(text)
            return
        report.setdefault('timers_failed', []).append(dict(result, attempt=attempt + 1))
        await asyncio.sleep(15)
    await asyncio.sleep(0)


def start_timer(action, report, timers):
    task = asyncio.create_task(fire_timer(action, report))
    timers.add(task)
    task.add_done_callback(timers.discard)
    report.setdefault('timers', []).append({'minutes': action['minutes'], 'text': action.get('text')})


async def home_action(text, report):
    home, _ = _tables()
    if not home or parse(text, home) is None:
        return
    try:
        result = await asyncio.wait_for(asyncio.to_thread(run_action, text, home, _call), 10)
    except Exception as exc:
        report['ha_error_type'] = type(exc).__name__
        return
    if result:
        report.setdefault('ha_actions', []).append(result)


def _call(domain, service, entity_id, extra=None):
    import ha
    return ha.call(domain, service, entity_id, extra)


async def scene_action(scene, report):
    try:
        result = await asyncio.wait_for(asyncio.to_thread(_run_scene, scene['entity_id']), 10)
    except Exception as exc:
        report['scene_error_type'] = type(exc).__name__
        return
    report.setdefault('scene_actions', []).append({'entity_id': scene['entity_id'], 'result': result})


def _run_scene(entity_id):
    import ha
    return ha.run_scene(entity_id)


async def handle(text, report, timers):
    """Return kind: timer/scene/home/music/music-failed/none."""
    timer = parse_timer(text)
    if timer:
        start_timer(timer, report, timers)
        return 'timer'
    home, scenes = _tables()
    scene = parse_scene(text, scenes) if scenes else None
    if scene:
        await scene_action(scene, report)
        return 'scene'
    if home and parse(text, home) is not None:
        await home_action(text, report)
        return 'home'
    music = parse_music(text)
    if music:
        result = await asyncio.to_thread(device.music, music)
        report.setdefault('music_actions', []).append(
            dict(result, query=music.get('query'), action=music.get('action')))
        return 'music' if result.get('ok') else 'music-failed'
    await home_action(text, report)
    return 'none'
