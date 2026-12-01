"""Music library tests: real files, real ffmpeg, real HTTP. No device needed."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import music
import music_http

TOKEN = 'test-token'


def tone(path, seconds=2):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', f'sine=frequency=440:duration={seconds}:sample_rate=44100',
                    str(path)], check=True, capture_output=True)


class LibraryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='music-test-'))
        root = cls.tmp / 'library'
        (root / 'Album').mkdir(parents=True)
        tone(root / '周杰伦 - 晴天.flac')
        tone(root / '测试曲目.wav')
        tone(root / 'Album' / 'Lossless.tta')
        tone(root / 'Album' / 'Old.aiff')
        cls.library = music.Library({'root': str(root), 'cache': str(cls.tmp / 'cache'),
                                     'rate': 48000, 'bits': 24, 'cache_gb': 1})
        cls.stats = cls.library.scan()
        cls.server = music_http.LibraryServer(cls.library, TOKEN, host='127.0.0.1', port=18899).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.httpd.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ----- index -----------------------------------------------------------
    def test_scan_counts_every_format(self):
        self.assertEqual(self.stats['tracks'], 4, self.stats)

    def test_tags_from_filename(self):
        hits = self.library.search('晴天')
        self.assertTrue(hits)
        self.assertEqual(hits[0]['title'], '晴天')
        self.assertEqual(hits[0]['artist'], '周杰伦')

    def test_search_matches_substring_and_empty_shuffles(self):
        self.assertTrue(self.library.search('测试'))
        self.assertEqual(len(self.library.search('', 3)), 3)

    # ----- conversion ------------------------------------------------------
    def test_native_file_is_not_transcoded(self):
        entry = self.library.search('测试曲目')[0]
        path, kind = self.library.source(entry)
        self.assertEqual(kind, 'audio/wav')
        self.assertEqual(path.suffix, '.wav')

    def test_lossless_container_is_converted_once(self):
        entry = self.library.search('Lossless')[0]
        self.assertFalse(entry['native'])
        path, kind = self.library.source(entry)
        self.assertEqual(kind, 'audio/flac')
        self.assertEqual(path.suffix, '.flac')
        probe = json.loads(subprocess.run(
            ['ffprobe', '-v', 'error', '-print_format', 'json', '-show_streams', str(path)],
            check=True, capture_output=True).stdout)['streams'][0]
        self.assertEqual(probe['sample_rate'], '48000')
        self.assertEqual(probe['codec_name'], 'flac')
        again, _ = self.library.source(entry)
        self.assertEqual(again, path)
        self.assertEqual(len(list((self.tmp / 'cache' / 'conv').glob('*.flac'))), 1)

    # ----- HTTP ------------------------------------------------------------
    def get(self, path, headers=None, code=200):
        request = urllib.request.Request('http://127.0.0.1:18899' + quote(path, safe='/?:=&'),
                                         headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.getcode(), response.read()
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, code, path)
            return exc.code, exc.read()

    def test_token_is_required(self):
        self.get('/music/search?q=x', code=403)

    def test_play_returns_queue_and_index(self):
        _, body = self.get(f'/music/play?token={TOKEN}&q=晴天')
        payload = json.loads(body)
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['index'], 0)
        self.assertTrue(payload['queue'][0]['url'].startswith('http://127.0.0.1:18899/music/stream?id='))
        self.assertIn(TOKEN, payload['queue'][0]['url'])

    def test_play_offset_wraps(self):
        _, body = self.get(f'/music/play?token={TOKEN}&q=Album&offset=5')
        payload = json.loads(body)
        self.assertTrue(payload['ok'])
        self.assertLess(payload['index'], len(payload['queue']))

    def test_stream_range_status(self):
        _, body = self.get(f'/music/play?token={TOKEN}&q=Lossless')
        url = json.loads(body)['queue'][0]['url'].split('127.0.0.1:18899')[1]
        request = urllib.request.Request('http://127.0.0.1:18899' + quote(url, safe='/?:=&'),
                                         headers={'Range': 'bytes=0-1023'})
        with urllib.request.urlopen(request, timeout=60) as response:
            self.assertEqual(response.getcode(), 206)
            self.assertEqual(len(response.read()), 1024)
            self.assertEqual(response.headers['Content-Range'].split('/')[1].isdigit(), True)


if __name__ == '__main__':
    unittest.main()
