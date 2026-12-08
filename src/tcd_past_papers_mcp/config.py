from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


CREDENTIALS_FILE = Path(
    os.environ.get("TCD_PAST_PAPERS_CREDENTIALS")
    or _xdg("XDG_CONFIG_HOME", ".config") / "tcd-past-papers" / "credentials"
)
CACHE_DIR = Path(os.environ.get("TCD_PAST_PAPERS_CACHE") or _xdg("XDG_CACHE_HOME", ".cache") / "tcd-past-papers")
DOWNLOAD_DIR = Path(os.environ.get("TCD_PAST_PAPERS_DOWNLOADS") or Path.home() / "Downloads" / "tcd-past-papers")
INDEX_MAX_AGE = float(os.environ.get("TCD_PAST_PAPERS_INDEX_MAX_AGE_HOURS", "168")) * 3600


class CredentialsError(Exception):
    pass


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str

    def __repr__(self) -> str:  # keep the password out of logs and tracebacks
        return f"Credentials(username={self.username!r}, password=***)"


def load_credentials() -> Credentials:
    """TCD_USERNAME / TCD_PASSWORD from the environment, else from the credentials file (KEY=VALUE lines)."""
    values = {k: os.environ[k] for k in ("TCD_USERNAME", "TCD_PASSWORD") if os.environ.get(k)}
    if len(values) < 2 and CREDENTIALS_FILE.exists():
        for line in CREDENTIALS_FILE.read_text().splitlines():
            key, sep, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if sep and key in ("TCD_USERNAME", "TCD_PASSWORD") and key not in values:
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                    value = value[1:-1]
                values[key] = value
    user, password = values.get("TCD_USERNAME", ""), values.get("TCD_PASSWORD", "")
    if not user or not password or user == "your_username":
        raise CredentialsError(
            f"No TCD credentials. Put TCD_USERNAME=... and TCD_PASSWORD=... (the college username and the "
            f"local web access password) in {CREDENTIALS_FILE}, or set them as environment variables."
        )
    return Credentials(user, password)
