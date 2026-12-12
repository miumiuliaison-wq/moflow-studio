"""Verified HTTP transport and text decoding."""

from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
import codecs
import re
import ssl

import certifi
import chardet
import httpx

from ..ascii_assets import asset_directory, ascii_copy


META_CHARSET = re.compile(rb"<meta\b[^>]*?charset\s*=\s*[\"']?\s*([\w.:+-]+)", re.I)
GB_ALIASES = {"gb2312", "gbk", "gb_2312-80", "x-gbk", "cp936", "ms936", "gb18030"}


def tls_context(ca_bundle):
    context = ssl.create_default_context()
    context.load_verify_locations(cadata=certifi.contents())
    if ca_bundle:
        # Let pathlib read the Unicode path and pass PEM data to OpenSSL.
        context.load_verify_locations(cadata=ca_bundle.read_text(encoding="utf-8-sig"))
    return context


@asynccontextmanager
async def curl_stream(url, settings, options):
    from curl_cffi import requests

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            async for chunk in received.aiter_content():
                yield chunk

    ca_path = ascii_copy(Path(certifi.where()), "cacert.pem")
    if settings.ca_bundle:
        ca = certifi.contents() + "\n" + settings.ca_bundle.read_text(encoding="utf-8-sig")
        with NamedTemporaryFile(dir=asset_directory(), prefix="ca-", suffix=".pem", delete=False) as pem:
            ca_path = Path(pem.name)
            pem.write(ca.encode("ascii"))
    try:
        async with requests.AsyncSession(timeout=settings.timeout_seconds, trust_env=False,
                                         verify=str(ca_path)) as session:
            # Redirects remain subject to the HTTPX URL guard.
            async with session.stream("GET", url, allow_redirects=False, headers=options.get("headers"),
                                      accept_encoding="identity") as received:
                headers = {k: v for k, v in received.headers.items() if k.lower() != "content-encoding"}
                response = httpx.Response(received.status_code, headers=headers, stream=Body(),
                                          request=httpx.Request("GET", url), extensions={"crawl_route": "curl"})
                try:
                    yield response
                finally:
                    await response.aclose()
    finally:
        if settings.ca_bundle:
            ca_path.unlink(missing_ok=True)


def decode_text(data: bytes, charset: str | None, *, html: bool = False) -> str:
    meta = META_CHARSET.search(data[:4096]) if html else None
    bom = next((name for prefix, name in (
        (codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ) if data.startswith(prefix)), None)
    candidates = [bom, charset, meta[1].decode("ascii") if meta else None, "utf-8"]
    for name in filter(None, candidates):
        try:
            return data.decode("gb18030" if name.lower() in GB_ALIASES else name)
        except (UnicodeError, LookupError):
            pass
    guess = chardet.detect(data[:65536])
    name = guess.get("encoding") if guess.get("confidence", 0) >= 0.5 else None
    if name and name.lower() in GB_ALIASES:
        name = "gb18030"
    if name:
        try:
            return data.decode(name)
        except (UnicodeError, LookupError):
            pass
    try:
        return data.decode("gb18030")
    except UnicodeError:
        return data.decode("utf-8", errors="replace")
