"""Spoken-intent parsing tests; no network, no device."""
import unittest

import assist

TABLE = {
    '阳台灯': ('light.yeelink_mbulb3_9aac_light', 'light', 'on'),
    '鱼缸灯': ('light.yeelink_mbulb3_9a9f_light', 'light', 'on'),
    '风扇': ('fan.dmaker_p8_92ac_fan', 'fan', 'off'),
    '灭蚊机': ('switch.zimi_v1_7318_mosquito_dispeller', 'switch', 'off'),
    '客厅的小米电视': ('media_player.ke_ting_de_xiao_mi_dian_shi', 'media_player', 'idle'),
    '空调': ('climate.air_conditioner', 'climate', 'off'),
}


class ParseTest(unittest.TestCase):
    def check(self, text, **expected):
        got = assist.parse(text, TABLE)
        for key, value in expected.items():
            self.assertEqual(got.get(key), value, f'{text} -> {got}')

    def test_switch_on(self):
        self.check('打开阳台灯', kind='toggle', service='turn_on', target='阳台灯')

    def test_switch_off(self):
        self.check('把风扇关掉', kind='toggle', service='turn_off', target='风扇')

    def test_query(self):
        self.check('阳台灯开着吗', kind='query', target='阳台灯')

    def test_ambiguous_switch_word(self):
        self.check('灭蚊机开一下', kind='toggle', service='turn_on', target='灭蚊机')

    def test_brightness(self):
        self.check('阳台灯亮度调到30', kind='brightness', level=30, target='阳台灯')

    def test_volume(self):
        self.check('电视音量调到20', kind='volume', level=20)

    def test_setpoint(self):
        self.check('空调温度调到26度', kind='setpoint', value=26, target='空调')

    def test_no_target(self):
        self.assertIsNone(assist.parse('今天天气怎么样', TABLE))

    def test_plain_chat(self):
        self.assertIsNone(assist.parse('给我讲个笑话', TABLE))


class RunTest(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def fake(self, domain, service, entity_id, extra):
        self.calls.append((domain, service, entity_id, extra))

    def test_toggle_calls_service(self):
        result = assist.run('打开阳台灯', TABLE, self.fake)
        self.assertEqual(result['action'], 'turn_on')
        self.assertEqual(self.calls, [('light', 'turn_on', 'light.yeelink_mbulb3_9aac_light', None)])

    def test_query_does_not_call(self):
        result = assist.run('风扇开着吗', TABLE, self.fake)
        self.assertEqual(result['state'], 'off')
        self.assertEqual(self.calls, [])

    def test_brightness_uses_pct(self):
        assist.run('阳台灯亮度调到40', TABLE, self.fake)
        self.assertEqual(self.calls[0][:2], ('light', 'turn_on'))
        self.assertEqual(self.calls[0][3], {'brightness_pct': 40})


class TimerTest(unittest.TestCase):
    def check(self, text, minutes, message):
        got = assist.parse_timer(text)
        self.assertIsNotNone(got, text)
        self.assertAlmostEqual(got['minutes'], minutes)
        self.assertEqual(got['text'], message, f'{text} -> {got}')

    def test_minutes(self):
        self.check('十分钟后提醒我关火', 10, '关火')
        self.check('提醒我二十分钟后关火', 20, '关火')
        self.check('半小时后提醒我看看汤', 30, '看看汤')
        self.check('一小时后提醒我收衣服', 60, '收衣服')
        self.check('三十分钟后提醒我关火', 30, '关火')

    def test_ignored(self):
        self.assertIsNone(assist.parse_timer('今天天气怎么样'))
        self.assertIsNone(assist.parse_timer('打开阳台灯'))
        self.assertIsNone(assist.parse_timer('二十小时后提醒我'))

    def test_does_not_run_now(self):
        self.assertIsNone(assist.parse('十分钟后提醒我关灯', TABLE))


class SceneTest(unittest.TestCase):
    TABLE = {'我出门了': ('script.leave', 'script'), '睡觉了': ('scene.sleep', 'scene')}

    def test_match(self):
        got = assist.parse_scene('我出门了', self.TABLE)
        self.assertEqual(got['entity_id'], 'script.leave')
        self.assertEqual(assist.parse_scene('该睡觉了', self.TABLE)['entity_id'], 'scene.sleep')

    def test_no_match(self):
        self.assertIsNone(assist.parse_scene('打开阳台灯', self.TABLE))
        self.assertIsNone(assist.parse_scene('', self.TABLE))
        self.assertIsNone(assist.parse_scene('我出门了', {}))


if __name__ == '__main__':
    unittest.main()


class MusicTest(unittest.TestCase):
    def test_play_extracts_title(self):
        self.assertEqual(assist.parse_music('放一首晴天'),
                         {'kind': 'music', 'action': 'play', 'query': '晴天'})
        self.assertEqual(assist.parse_music('我想听周杰伦的歌'),
                         {'kind': 'music', 'action': 'play', 'query': '周杰伦'})

    def test_transport_words(self):
        for text, action in (('下一首', 'next'), ('上一曲', 'prev'), ('暂停', 'pause'),
                             ('继续播放', 'resume'), ('关掉音乐', 'stop')):
            self.assertEqual(assist.parse_music(text)['action'], action, text)

    def test_non_music_text_ignored(self):
        self.assertIsNone(assist.parse_music('今天天气怎么样'))
        self.assertIsNone(assist.parse_music('打开阳台灯'))

    def test_home_assistant_still_wins(self):
        self.assertIsNotNone(assist.parse('打开阳台灯', TABLE))
