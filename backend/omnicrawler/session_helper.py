"""Open a visible browser and save a user-confirmed Playwright session."""

import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from playwright.async_api import BrowserContext, async_playwright

from .config import Settings, web_url


def load_state(path: Path) -> dict:
    state = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(state, dict) or not all(
        isinstance(state.get(key), list) for key in ("cookies", "origins")
    ):
        raise ValueError("登录快照需要包含 Playwright 的 cookies 和 origins 数组")
    return state


async def save_state(context: BrowserContext, path: Path) -> None:
    state = await context.storage_state(indexed_db=True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        tmp_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


async def initialize(url: str, output: Path, profile: Path | None, state: Path | None, channel: str) -> None:
    async with async_playwright() as pw:
        if profile:
            context = await pw.chromium.launch_persistent_context(profile, headless=False, channel=channel)
        else:
            browser = await pw.chromium.launch(headless=False, channel=channel)
            context = await browser.new_context(storage_state=load_state(state) if state else None)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            await asyncio.to_thread(input, "在浏览器中完成登录并确认目标页面可访问，然后回此窗口按 Enter 保存：")
            await save_state(context, output)
        finally:
            await context.close()
    print(f"已保存会话快照 {output.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=web_url)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--headed", action="store_true", help="Use a visible browser (default)")
    parser.add_argument("--output", type=Path, default=Path(".sessions/storage_state.json"))
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--profile", type=Path, help="已关闭的专用 Chromium 用户数据目录")
    sources.add_argument("--state", type=Path, help="载入已授权的 Playwright 快照")
    args = parser.parse_args()
    settings = Settings.load(args.config)
    asyncio.run(initialize(args.url, args.output, args.profile, args.state, settings.browser_channel))


if __name__ == "__main__":
    main()
