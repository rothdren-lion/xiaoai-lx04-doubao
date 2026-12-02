"""Action dispatch: timers fire and report without a device."""
import asyncio
import unittest

import actions
import device


class TimerTest(unittest.IsolatedAsyncioTestCase):
    async def test_timer_fires_and_reports(self):
        calls = []
        original = device.notify
        device.notify = lambda text: calls.append(text) or {'ok': True}
        try:
            report, timers = {}, set()
            action = {'kind': 'timer', 'minutes': 0.002, 'text': '关火'}
            actions.start_timer(action, report, timers)
            self.assertEqual(report['timers'], [{'minutes': 0.002, 'text': '关火'}])
            await asyncio.sleep(0.3)
            self.assertEqual(calls, ['提醒：关火'])
            self.assertEqual(report['timers_fired'], ['关火'])
        finally:
            device.notify = original

    async def test_handle_routes_timer(self):
        report, timers = {}, set()
        original = device.notify
        device.notify = lambda text: {'ok': True}
        try:
            kind = await actions.handle('三十秒后提醒我关火', report, timers)
            self.assertEqual(kind, 'timer')
            self.assertEqual(report['timers'][0]['minutes'], 0.5)
        finally:
            device.notify = original
            for task in list(timers):
                task.cancel()


if __name__ == '__main__':
    unittest.main()
