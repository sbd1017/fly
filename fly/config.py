"""Settings from the environment (systemd unit in production, scripts/dev.sh in development).

Data and the phrase hash live in the data directory (var/, 0700, service user). Nothing secret is in git.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.1.0"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENVIRONMENTS = ("production", "development", "test")


@dataclass
class Settings:
    env: str = "production"
    data_dir: Path = PROJECT_ROOT / "var"
    host: str = "127.0.0.1"
    port: int = 8784
    base_path: str = "/fly"
    public_origins: tuple = ()
    secure_cookies: bool = True
    session_idle_minutes: int = 480
    session_absolute_hours: int = 72
    trusted_proxy: str = "127.0.0.1"
    entrance_max_failures: int = 5
    entrance_window_seconds: int = 900
    entrance_overall_failures: int = 30
    max_upload_bytes: int = 15 * 1024 * 1024
    # Site-login mode: trust a login done by the reverse proxy instead of Fly's own phrase. Only requests that nginx
    # marks with the shared secret (X-Fly-Site-Auth) and X-Site-User: owner are trusted; anything else falls back to the
    # phrase entrance, which stays closed while no phrase is set.
    site_auth: bool = False
    site_auth_key_file: Path | None = None
    # Public demo mode: made-up data only (python -m fly.cli demo-seed), no sign-in, and nothing can be changed.
    demo: bool = False

    def site_auth_key(self) -> str | None:
        candidates = []
        if os.environ.get("CREDENTIALS_DIRECTORY"):
            candidates.append(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "site-auth-key")
        if self.site_auth_key_file:
            candidates.append(self.site_auth_key_file)
        for path in candidates:
            try:
                key = path.read_text().strip()
            except OSError:
                continue
            if len(key) >= 32:
                return key
        return None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fly.sqlite3"

    @property
    def phrase_file(self) -> Path:
        return self.data_dir / "entrance.json"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def load_settings() -> Settings:
    env = os.environ
    s = Settings()
    s.env = env.get("FLY_ENV", "production")
    if s.env not in ENVIRONMENTS:
        raise SystemExit(f"FLY_ENV must be one of {', '.join(ENVIRONMENTS)}")
    if env.get("FLY_DATA_DIR"):
        s.data_dir = Path(env["FLY_DATA_DIR"])
    s.host = env.get("FLY_HOST", s.host)
    s.port = int(env.get("FLY_PORT", s.port))
    if env.get("FLY_PUBLIC_ORIGINS"):
        s.public_origins = tuple(o.strip().rstrip("/") for o in env["FLY_PUBLIC_ORIGINS"].split(",") if o.strip())
    s.secure_cookies = s.is_production or env.get("FLY_SECURE_COOKIES", "1") != "0"
    s.site_auth = env.get("FLY_SITE_AUTH", "0") == "1"
    if env.get("FLY_SITE_AUTH_KEY_FILE"):
        s.site_auth_key_file = Path(env["FLY_SITE_AUTH_KEY_FILE"])
    s.demo = env.get("FLY_DEMO", "0") == "1"
    if s.demo:
        s.site_auth = False
        s.session_absolute_hours = 12
    return s
