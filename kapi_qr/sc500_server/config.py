import json
import os
from dataclasses import dataclass, asdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"


@dataclass
class BridgeConfig:
    # Local SC500D WebSocket server (LAN)
    ws_host: str = "0.0.0.0"
    ws_port: int = 7788

    # Local management dashboard & LAN REST API
    http_host: str = "0.0.0.0"
    http_port: int = 8080
    local_api_key: str = ""  # Optional: if set, external Flutter/API clients send Bearer or X-Api-Key
    cors_allowed_origins: str = "*"

    # Remote server (api.gudeteknoloji.com.tr)
    remote_enabled: bool = False
    remote_api_base: str = "https://api.gudeteknoloji.com.tr"
    remote_ws_url: str = "wss://api.gudeteknoloji.com.tr/ws/bridge"
    remote_logs_endpoint: str = "/api/v1/access/logs/batch"
    remote_users_endpoint: str = "/api/v1/access/users/sync"
    remote_qrcodes_endpoint: str = "/api/v1/access/qrcodes/sync"
    site_id: str = "SITE-01"
    bridge_id: str = "GUVENLIK-PC-01"
    api_token: str = ""

    # Offline signed QR verification secret (shared with api.gudeteknoloji.com.tr)
    offline_qr_secret: str = "CHANGE-ME-SHARED-HMAC-SECRET"
    offline_qr_prefix: str = "GUDE"

    # Sync & reconciliation intervals (seconds)
    log_sync_interval_sec: int = 10
    user_pull_interval_sec: int = 30
    reconcile_on_connect: bool = True
    device_cmd_timeout_sec: float = 10.0

    # Paths
    db_path: str = str(BASE_DIR / "sc500_bridge.db")
    photos_dir: str = str(BASE_DIR / "photos")


def load_config(path: Path = CONFIG_PATH) -> BridgeConfig:
    cfg = BridgeConfig()
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        for k, v in raw.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
    else:
        path.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")

    # Optional environment overrides
    env_map = {
        "SC500_WS_PORT": ("ws_port", int),
        "SC500_HTTP_PORT": ("http_port", int),
        "GUDE_REMOTE_ENABLED": ("remote_enabled", lambda s: s.lower() in ("1", "true", "yes")),
        "GUDE_REMOTE_API_BASE": ("remote_api_base", str),
        "GUDE_REMOTE_WS_URL": ("remote_ws_url", str),
        "GUDE_API_TOKEN": ("api_token", str),
        "GUDE_OFFLINE_QR_SECRET": ("offline_qr_secret", str),
    }
    for env_key, (attr, caster) in env_map.items():
        if env_key in os.environ and os.environ[env_key] != "":
            setattr(cfg, attr, caster(os.environ[env_key]))

    Path(cfg.photos_dir).mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: BridgeConfig, path: Path = CONFIG_PATH):
    path.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")

