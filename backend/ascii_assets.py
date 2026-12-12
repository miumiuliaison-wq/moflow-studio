"""Stage assets consumed by native Windows libraries at ASCII-only paths."""
import os
import shutil
import tempfile
from pathlib import Path
from threading import Lock

import certifi

_CACHE_LOCK = Lock()


def asset_directory() -> Path:
    candidates = [Path(tempfile.gettempdir())]
    if os.name == "nt" and os.environ.get("PUBLIC"):
        candidates.append(Path(os.environ["PUBLIC"]))
    for root in candidates:
        if str(root).isascii():
            directory = root / "moflow_assets"
            try:
                directory.mkdir(parents=True, exist_ok=True)
                return directory
            except OSError:
                continue
    raise OSError("找不到可写的 ASCII 临时目录，请检查 TEMP")


def ascii_copy(source: Path, name: str | None = None) -> Path:
    with _CACHE_LOCK:
        target = asset_directory() / (name or source.name)
        stat = source.stat()
        if target.exists():
            cached = target.stat()
            if cached.st_size == stat.st_size and cached.st_mtime_ns == stat.st_mtime_ns:
                return target
        fd, temporary = tempfile.mkstemp(dir=target.parent)
        os.close(fd)
        try:
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return target


def initialize_assets(pose_model: Path | None = None) -> Path:
    import cv2

    bundle = ascii_copy(Path(certifi.where()), "cacert.pem")
    ascii_copy(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    if pose_model and pose_model.is_file():
        ascii_copy(pose_model)
    for key in ("CURL_CA_BUNDLE", "SSL_CERT_FILE"):
        os.environ.setdefault(key, str(bundle))
    return bundle
