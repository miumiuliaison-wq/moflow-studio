"""LibreGet (libreget-cli / yt-dlp) unified multi-platform search & download adapter."""
from __future__ import annotations
import asyncio, json, os, re, shutil, sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DOUYIN_HOSTS = (
    'douyin.com', 'iesdouyin.com', 'v.douyin.com', 'douyinvod.com',
)

SEARCH_PREFIXES = {
    'bilibili': 'bilisearch{count}:{query}',
    'youtube': 'ytsearch{count}:{query}',
    'all': 'ytsearch{count}:{query}',
}


def find_binary(names: tuple[str, ...]) -> str | None:
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent)) / 'media-tools'
    for name in names:
        for ext in ('.exe', ''):
            candidate = base / (name + ext)
            if candidate.is_file():
                return str(candidate)
        found = shutil.which(name)
        if found:
            return found
    return None


def is_url(value: str) -> bool:
    u = urlparse(value.strip())
    return u.scheme in {'http', 'https'} and bool(u.hostname)


def is_douyin_input(value: str) -> bool:
    text = value.strip()
    if text.isdigit():
        return True
    if not is_url(text):
        return 'douyin.com' in text.lower()
    host = (urlparse(text).hostname or '').lower()
    return any(host == d or host.endswith('.' + d) for d in DOUYIN_HOSTS)


def is_external_url(value: str) -> bool:
    text = value.strip()
    return is_url(text) and not is_douyin_input(text)


class LibreGetAdapter:
    """Bridges OpenSelena/libreget (`libreget-cli`) with automatic `yt-dlp` fallback."""

    def status(self) -> dict[str, Any]:
        libreget_bin = find_binary(('libreget-cli', 'libreget'))
        ytdlp_bin = find_binary(('yt-dlp',))
        ffmpeg_bin = find_binary(('ffmpeg',))
        return {
            'libreget_cli': libreget_bin or '',
            'yt_dlp': ytdlp_bin or '',
            'ffmpeg': ffmpeg_bin or '',
            'available': bool(libreget_bin or ytdlp_bin),
            'engine': 'libreget-cli' if libreget_bin else ('yt-dlp' if ytdlp_bin else 'none'),
        }

    async def _run(self, args: list[str], timeout: int = 180) -> tuple[int, str, str]:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=0x08000000 if os.name == 'nt' else 0,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except BaseException:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
        return proc.returncode or 0, out.decode(errors='replace'), err.decode(errors='replace')

    async def info(self, url: str) -> dict[str, Any]:
        if not is_url(url):
            raise ValueError('请提供有效的 http/https 链接')
        ytdlp = find_binary(('yt-dlp',))
        libreget = find_binary(('libreget-cli', 'libreget'))
        if ytdlp:
            code, out, err = await self._run([ytdlp, '--dump-single-json', '--no-playlist', '--no-warnings', url], timeout=60)
            if code != 0:
                raise ValueError('链接解析失败：' + (err.strip() or out.strip())[:240])
            raw = json.loads(out)
            return self._normalize_item(raw, fallback_url=url)
        if libreget:
            code, out, err = await self._run([libreget, 'info', url], timeout=60)
            if code != 0:
                raise ValueError('LibreGet 解析失败：' + (err.strip() or out.strip())[:240])
            return {
                'id': re.sub(r'[^a-zA-Z0-9_-]+', '_', url)[-48:],
                'title': (out.strip().splitlines() or [url])[0][:120],
                'author': urlparse(url).hostname or '全网素材',
                'duration': 0,
                'cover': '',
                'source': url,
                'platform': urlparse(url).hostname or 'web',
                'stats': {},
            }
        raise ValueError('未找到 libreget-cli 或 yt-dlp，请先安装下载引擎')

    async def search(self, keyword: str, platform: str = 'bilibili', count: int = 12) -> list[dict[str, Any]]:
        keyword = keyword.strip()
        if not keyword:
            return []
        if is_url(keyword):
            return [await self.info(keyword)]
        ytdlp = find_binary(('yt-dlp',))
        if not ytdlp:
            raise ValueError('全网关键词检索需要 yt-dlp（LibreGet 内核组件）')
        count = max(1, min(int(count), 30))
        template = SEARCH_PREFIXES.get(platform, SEARCH_PREFIXES['all'])
        query = template.format(count=count, query=keyword)
        code, out, err = await self._run(
            [ytdlp, '--flat-playlist', '--dump-json', '--no-warnings', query],
            timeout=90,
        )
        if code != 0 and not out.strip():
            raise ValueError('全网搜索失败：' + err.strip()[:240])
        items: list[dict[str, Any]] = []
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            items.append(self._normalize_item(raw, default_platform=platform))
        return items

    async def download(
        self,
        url: str,
        output_dir: Path,
        prefix: str = 'lg',
        cookies_file: Path | None = None,
    ) -> dict[str, Any]:
        if not is_url(url):
            raise ValueError('请提供有效的 http/https 链接')
        output_dir.mkdir(parents=True, exist_ok=True)
        libreget = find_binary(('libreget-cli', 'libreget'))
        ytdlp = find_binary(('yt-dlp',))

        if libreget:
            if cookies_file and cookies_file.is_file():
                await self._run([libreget, 'import-cookies', str(cookies_file)], timeout=30)
            before = {p.resolve() for p in output_dir.iterdir() if p.is_file()}
            code, out, err = await self._run(
                [libreget, 'download', url, '-q', '1080', '-o', str(output_dir)],
                timeout=300,
            )
            if code == 0:
                after = [p for p in output_dir.iterdir() if p.is_file() and p.resolve() not in before]
                if after:
                    downloaded = max(after, key=lambda p: p.stat().st_size)
                    meta = {
                        'id': downloaded.stem[:64],
                        'title': downloaded.stem[:120],
                        'author': urlparse(url).hostname or '全网素材',
                        'source': url,
                        'platform': urlparse(url).hostname or 'web',
                        'engine': 'libreget-cli',
                    }
                    return {'path': downloaded, 'media': meta}
            if not ytdlp:
                raise ValueError('LibreGet 下载失败：' + (err.strip() or out.strip())[:240])

        if not ytdlp:
            raise ValueError('未找到 libreget-cli 或 yt-dlp，请先安装下载引擎')

        has_ffmpeg = bool(find_binary(('ffmpeg',)))
        fmt = 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best' if has_ffmpeg else 'best[ext=mp4]/best'
        template = str(output_dir / f'{prefix}_%(id)s.%(ext)s')
        cmd = [
            ytdlp,
            '--no-playlist',
            '--no-warnings',
            '--print-json',
            '-f', fmt,
            '-o', template,
        ]
        if has_ffmpeg:
            cmd += ['--merge-output-format', 'mp4']
        if cookies_file and cookies_file.is_file():
            cmd += ['--cookies', str(cookies_file)]
        cmd.append(url)
        code, out, err = await self._run(cmd, timeout=300)
        if code != 0:
            raise ValueError('全网下载失败：' + (err.strip() or out.strip())[:240])

        raw = {}
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith('{'):
                try:
                    raw = json.loads(line)
                    break
                except json.JSONDecodeError:
                    pass
        candidates = sorted(
            [p for p in output_dir.glob(f'{prefix}_*') if p.is_file() and not p.name.endswith('.part')],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            raise ValueError('下载完成但未找到输出文件')
        media = self._normalize_item(raw, fallback_url=url)
        media['engine'] = 'yt-dlp'
        return {'path': candidates[0], 'media': media}

    @staticmethod
    def _normalize_item(raw: dict[str, Any], fallback_url: str = '', default_platform: str = 'web') -> dict[str, Any]:
        source = str(raw.get('webpage_url') or raw.get('url') or fallback_url)
        host = urlparse(source).hostname or default_platform
        item_id = str(raw.get('id') or re.sub(r'[^a-zA-Z0-9_-]+', '_', source)[-32:])
        return {
            'id': item_id,
            'title': str(raw.get('title') or item_id)[:140],
            'author': str(raw.get('uploader') or raw.get('channel') or host)[:80],
            'author_id': str(raw.get('uploader_id') or raw.get('channel_id') or ''),
            'duration': float(raw.get('duration') or 0),
            'cover': str(raw.get('thumbnail') or ''),
            'source': source,
            'platform': str(raw.get('extractor_key') or host),
            'stats': {
                'digg_count': raw.get('like_count'),
                'play_count': raw.get('view_count'),
            },
            'published': raw.get('timestamp'),
        }
