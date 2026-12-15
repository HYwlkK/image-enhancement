import hashlib
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .model_paths import MODEL_ROOT

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("MANXIANG_DATA_DIR", str(Path(tempfile.gettempdir()) / "manxiang-runtime"))
        ).resolve()
    )
    styles_file: Path = ROOT / "backend/config/styles.json"
    models_dir: Path = MODEL_ROOT
    frontend_dir: Path = ROOT / "frontend/dist"
    max_file_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 20_000_000
    max_edge: int = 1920
    max_queued: int = 5
    run_timeout: float = 120
    ai_run_timeout: float = 300
    video_run_timeout: float = 300
    queue_timeout: float = 1800
    retention: float = 24 * 3600
    cleanup_interval: float = 600
    auto_cleanup: bool = field(default_factory=lambda: os.getenv("MANXIANG_AUTO_CLEANUP") == "1")
    cookie_secure: bool = field(default_factory=lambda: os.getenv("MANXIANG_SECURE_COOKIE") == "1")
    public_origin: str = field(
        default_factory=lambda: os.getenv("MANXIANG_PUBLIC_ORIGIN", "").rstrip("/")
    )
    allowed_hosts: list[str] = field(
        default_factory=lambda: os.getenv(
            "MANXIANG_ALLOWED_HOSTS", "localhost,127.0.0.1,::1,testserver"
        ).split(",")
    )

    @property
    def instance_id(self) -> str:
        scope = "\0".join(os.path.normcase(str(path)) for path in (ROOT, self.data_dir))
        return hashlib.sha256(scope.encode("utf-8")).hexdigest()


class InstanceLock:
    """Prevent two API workers from recovering/processing the same SQLite jobs."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.handle = (directory / "service.lock").open("a+b")
        self.handle.seek(0)
        self.handle.write(b"0")
        self.handle.flush()
        self.handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            raise RuntimeError(
                "数据目录正在使用，请关闭其他实例；仅支持一个 API worker。"
            ) from None

    def close(self):
        self.handle.close()
