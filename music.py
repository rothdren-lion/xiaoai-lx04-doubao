"""Local or NAS music library: index, search, and cross-format streaming.

Native containers are handed to the speaker untouched. Everything else is
decoded once with ffmpeg into a normalised FLAC cached on disk, so the device
only ever receives one stream format.
"""
import hashlib
import json
import os
import random
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NATIVE = {'.flac', '.wav', '.mp3', '.m4a', '.aac', '.ogg', '.opus'}
CONVERT = {'.ape', '.dff', '.dsf', '.wma', '.tta', '.aiff', '.aif', '.wv'}
EXTS = NATIVE | CONVERT
MIME = {'.flac': 'audio/flac', '.wav': 'audio/wav', '.mp3': 'audio/mpeg',
        '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.ogg': 'audio/ogg',
        '.opus': 'audio/ogg'}
DSD = {'.dff', '.dsf'}


def _clean(value):
    return ' '.join(str(value or '').split())


class Library:
    """One library root plus one conversion cache. Scanning is incremental."""

    def __init__(self, config=None):
        config = config or {}
        self.root = Path(os.path.expanduser(config.get('root') or '~/music'))
        self.cache = Path(os.path.expanduser(config.get('cache') or '~/music-cache'))
        self.rate = int(config.get('rate') or 48000)
        self.bits = int(config.get('bits') or 24)
        self.limit = int(float(config.get('cache_gb') or 60) * 1024 ** 3)
        self.index_file = self.cache / 'index.json'
        self.work = self.cache / 'conv'
        self.lock = threading.Lock()
        self.entries = []
        self.by_id = {}
        self.load()

    # ----- index -----------------------------------------------------------
    def load(self):
        try:
            data = json.loads(self.index_file.read_text())
        except Exception:
            data = {}
        self.entries = data.get('entries') or []
        self.by_id = {e['id']: e for e in self.entries}
        if data.get('root') != str(self.root):
            self.entries = []
            self.by_id = {}

    def save(self):
        self.cache.mkdir(parents=True, exist_ok=True)
        payload = {'root': str(self.root), 'rate': self.rate, 'bits': self.bits,
                   'entries': self.entries}
        temp = self.index_file.with_suffix('.tmp')
        temp.write_text(json.dumps(payload, ensure_ascii=False))
        temp.replace(self.index_file)

    def scan(self, workers=8):
        """Walk the root, ffprobe what changed, drop what disappeared.

        A NAS root costs a network round trip per file, so probing runs in a
        small thread pool; unchanged entries are reused from the index.
        """
        known = {e['rel']: e for e in self.entries}
        pending, found, added, changed = [], [], 0, 0
        if self.root.is_dir():
            for path in sorted(self.root.rglob('*')):
                if not path.is_file() or path.suffix.lower() not in EXTS:
                    continue
                rel = path.relative_to(self.root).as_posix()
                try:
                    stat = path.stat()
                except OSError:
                    continue
                old = known.get(rel)
                if old and old.get('mtime') == stat.st_mtime and old.get('size') == stat.st_size:
                    found.append(old)
                    continue
                pending.append((path, rel, stat, old))
        if pending:
            with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
                results = list(pool.map(lambda item: self._probe(item[0], item[1], item[2]), pending))
            for (_, _, _, old), entry in zip(pending, results):
                if not entry:
                    continue
                found.append(entry)
                changed += 1
                added += 1 if old is None else 0
        with self.lock:
            self.entries = found
            self.by_id = {e['id']: e for e in found}
        self.save()
        return {'tracks': len(found), 'added': added, 'changed': changed,
                'root': str(self.root)}

    def _probe(self, path, rel, stat):
        meta = {}
        try:
            out = subprocess.run(
                ['ffprobe', '-v', 'error', '-print_format', 'json',
                 '-show_format', '-show_streams', str(path)],
                capture_output=True, timeout=60).stdout
            meta = json.loads(out or b'{}')
        except Exception:
            return None
        stream = next((s for s in meta.get('streams') or []
                       if s.get('codec_type') == 'audio'), {})
        tags = {k.lower(): v for k, v in (meta.get('format', {}).get('tags') or {}).items()}
        stem = path.stem
        title = _clean(tags.get('title')) or stem
        artist = _clean(tags.get('artist') or tags.get('album_artist'))
        album = _clean(tags.get('album'))
        if not artist and ' - ' in stem:
            artist, title = [_clean(p) for p in stem.split(' - ', 1)]
        try:
            duration = float(meta.get('format', {}).get('duration') or 0)
        except (TypeError, ValueError):
            duration = 0.0
        suffix = path.suffix.lower()
        return {'id': hashlib.sha1(rel.encode()).hexdigest()[:12],
                'rel': rel, 'path': str(path), 'ext': suffix,
                'native': suffix in NATIVE,
                'codec': stream.get('codec_name') or '',
                'sr': int(stream.get('sample_rate') or 0),
                'bits': int(stream.get('bits_per_raw_sample') or stream.get('bits_per_sample') or 0),
                'channels': int(stream.get('channels') or 0),
                'duration': round(duration, 2),
                'title': title, 'artist': artist, 'album': album,
                'mtime': stat.st_mtime, 'size': stat.st_size}

    # ----- query -----------------------------------------------------------
    def search(self, query, limit=20):
        needle = ''.join(str(query or '').lower().split())
        if not needle:
            pool = list(self.entries)
            random.shuffle(pool)
            return pool[:limit]
        scored = []
        for entry in self.entries:
            haystack = ''.join((entry['title'] + entry['artist'] + entry['album'] + entry['rel']).lower().split())
            if needle in haystack:
                scored.append((0 if haystack.startswith(needle) else 1, entry))
                continue
            hits = sum(1 for part in needle if part in haystack)
            if hits >= max(2, len(needle) * 2 // 3):
                scored.append((2, entry))
        scored.sort(key=lambda item: (item[0], item[1]['title']))
        return [entry for _, entry in scored[:limit]]

    def get(self, track_id):
        return self.by_id.get(str(track_id))

    def public(self, entry):
        return {'id': entry['id'], 'title': entry['title'], 'artist': entry['artist'],
                'album': entry['album'], 'duration': entry['duration']}

    # ----- streaming -------------------------------------------------------
    def source(self, entry):
        """Return (path, content_type) ready for the device."""
        path = Path(entry['path'])
        if entry['native']:
            return path, MIME.get(entry['ext'], 'audio/flac')
        return self.convert(entry), 'audio/flac'

    def convert(self, entry):
        self.work.mkdir(parents=True, exist_ok=True)
        target = self.work / (entry['id'] + '.flac')
        if target.exists() and target.stat().st_mtime >= entry['mtime']:
            os.utime(target)
            return target
        source = Path(entry['path'])
        bits = entry.get('bits') or 16
        filters = 'lowpass=30000,volume=-6dB' if entry['ext'] in DSD or entry['codec'].startswith('dsd') else 'aresample=resampler=soxr'
        temp = target.with_suffix('.part')
        command = ['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-map', '0:a:0',
                   '-af', filters, '-ar', str(self.rate),
                   '-sample_fmt', 's32' if bits >= 24 else 's16',
                   '-f', 'flac', str(temp)]
        subprocess.run(command, check=True, capture_output=True, timeout=900)
        temp.replace(target)
        self.evict()
        return target

    def evict(self):
        files = sorted((p for p in self.work.glob('*.flac')), key=lambda p: p.stat().st_atime)
        total = sum(p.stat().st_size for p in files)
        for path in files:
            if total <= self.limit:
                break
            total -= path.stat().st_size
            try:
                path.unlink()
            except OSError:
                pass

    def stats(self):
        size = 0
        if self.work.is_dir():
            for path in self.work.glob('*.flac'):
                try:
                    size += path.stat().st_size
                except OSError:
                    pass
        return {'tracks': len(self.entries), 'root': str(self.root),
                'cache_mb': round(size / 1048576, 1),
                'cache_limit_gb': round(self.limit / 1073741824, 1),
                'rate': self.rate, 'bits': self.bits}
