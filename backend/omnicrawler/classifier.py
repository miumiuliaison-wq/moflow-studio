"""Classify a document before extracting data or starting a second request."""

import re
from urllib.parse import urlsplit

from selectolax.lexbor import LexborHTMLParser


LOGIN_PATH = re.compile(r"/(?:login|signin|sign-in|log-in|sso|oauth2?/authorize)(?:/|$)", re.I)
LOGIN_PROMPT = re.compile(r"sign in to (?:continue|access|view)|log in to (?:continue|access|view)|"
                          r"please (?:sign|log) in|请先登录|登录后(?:查看|继续|访问)", re.I)
LOGIN_HEADING = re.compile(r"(?:sign[ -]?in|log[ -]?in|登录|用户登录|账号登录)", re.I)
BLOCK_HEADING = re.compile(r"^(?:just a moment|access denied|request blocked|"
                           r"verify (?:that )?you are human|checking your browser|403 forbidden|robot check|"
                           r"安全验证|人机验证|访问受限|请求被拦截|请完成安全验证)(?:[.!…\s！。]*$)", re.I)
NOT_FOUND_HEADING = re.compile(r"^(?:404(?:[\s:\-–]+(?:page )?not found)?|page not found|"
                               r"找不到页面|页面不存在|页面未找到)(?:[.!…\s！。]*$)", re.I)
EMPTY_TEXT = re.compile(r"^(?:loading(?:…|\.{1,3})?|加载中(?:…|\.{1,3})?)?$", re.I)
CHALLENGE = '#challenge-form, #cf-challenge-running, iframe[src*="/challenge-platform/"], #px-captcha'
BLOCK_PATH = re.compile(r"/(?:captcha|punish|security-check|risk-verify)(?:/|$)", re.I)


def status_outcome(status: int, headers) -> tuple[str, str] | None:
    if headers.get("cf-mitigated", "").lower() == "challenge" or status in {403, 429, 451}:
        return "BLOCKED", f"HTTP {status}" if status >= 400 else "响应声明为挑战页"
    if status == 401:
        return "AUTH_REQUIRED", "HTTP 401"
    if status in {404, 410}:
        return "NOT_FOUND", f"HTTP {status}"
    return None


def classify(tree: LexborHTMLParser, url: str, threshold: int, density_threshold: float) -> tuple[str, str]:
    has_script = tree.css_first('script[src], script[type="module"], script:not([type]), '
                                'script[type="text/javascript"]') is not None
    noscript = " ".join(node.text(strip=True).lower() for node in tree.css("noscript"))
    busy = tree.css_first('[aria-busy="true"], .skeleton, [data-skeleton]') is not None
    title = tree.css_first("title")
    headings = [node.text(separator=" ", strip=True) for node in tree.css("h1, main h2")[:4]]
    labels = headings + ([title.text(separator=" ", strip=True)] if title else [])
    if (BLOCK_PATH.search(urlsplit(url).path) or tree.css_first(CHALLENGE)
            or any(BLOCK_HEADING.fullmatch(label) for label in labels)):
        return "BLOCKED", "检测到风控验证页"
    tree.strip_tags(["script", "style", "template", "noscript", "nav", "footer"])
    for node in reversed(tree.css('[hidden], [aria-hidden="true"], '
                                  '[style*="display:none"], [style*="display: none"]')):
        node.decompose()
    body = tree.body or tree.root
    main = tree.css_first("main, article, [role=main]")
    content = main or body
    visible = content.text(separator=" ", strip=True) if content else ""
    if (LOGIN_PATH.search(urlsplit(url).path) or any(LOGIN_HEADING.fullmatch(label) or LOGIN_PROMPT.search(label) for label in labels)
            or (len(visible) < max(300, threshold) and LOGIN_PROMPT.search(visible))
            or (tree.css_first('form input[type="password"]') and len(visible) < max(500, threshold))):
        return "AUTH_REQUIRED", "检测到登录页或登录提示"
    if any(NOT_FOUND_HEADING.fullmatch(label) for label in labels):
        return "NOT_FOUND", "HTTP 成功响应包含页面不存在提示"
    mount = tree.css_first("#app, #root, #__next, #__nuxt, app-root, #app-root")
    if mount:
        mount_text = mount.text(separator=" ", strip=True)
        mount_empty = EMPTY_TEXT.fullmatch(mount_text) and not mount.css_first(
            "img[src], video[src], iframe[src], canvas, svg, input, select, textarea, table"
        )
    else:
        mount_empty = False
    text_count = sum(not ch.isspace() for ch in visible)
    density = text_count / max(len(content.html) if content else 0, 1)
    js_notice = "enable javascript" in noscript or "启用javascript" in noscript.replace(" ", "")
    sparse = text_count < threshold and density < density_threshold
    empty_app = mount_empty and (main is None or sparse or EMPTY_TEXT.fullmatch(visible))
    if has_script and (empty_app or (text_count < threshold and
                       (busy or js_notice or not visible or (sparse and EMPTY_TEXT.fullmatch(visible))))):
        return "JS_REQUIRED", "检测到待渲染的应用壳或加载占位"
    return "OK", ""
