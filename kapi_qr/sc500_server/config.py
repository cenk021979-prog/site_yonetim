import json
import os
from dataclasses import dataclass, asdict, field
from pathlib import Path

from dpapi_store import DPAPI_LM_PREFIX, DPAPI_PREFIX, is_dpapi_supported, protect_secret, unprotect_secret

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

_PLACEHOLDER_TOKENS = {"", "BURAYA_UZAK_SUNUCU_TOKEN", "CHANGE-ME"}


@dataclass
class BridgeConfig:
    # Local SC500D WebSocket server (LAN)
    ws_host: str = "0.0.0.0"
    ws_port: int = 7788

    # Local management dashboard & LAN REST API
    http_host: str = "0.0.0.0"
    http_port: int = 8080
    local_api_key: str = ""  # Optional: if set, external Flutter/API clients send Bearer or X-Api-Key
    cors_allowed_origins: str = "http://127.0.0.1:8080,http://localhost:8080"

    # Local UDP door control (SmartKeyPass LOCALCTRL_V2 + LOCALCTRL_V3 compatible)
    local_ctrl_enabled: bool = True
    local_ctrl_port: int = 8765
    local_ctrl_accept_v2: bool = True

    # SC500D device SN + IP allowlist (empty = allow all for backward compatibility)
    allowed_devices: list = field(default_factory=list)

    # Remote server (api.gudeteknoloji.com.tr — F1 /bridge/v1 contract)
    remote_enabled: bool = False
    remote_api_base: str = "https://api.gudeteknoloji.com.tr"
    remote_ws_url: str = "wss://api.gudeteknoloji.com.tr/ws/bridge"  # Legacy field preserved for compatibility
    remote_claim_endpoint: str = "/bridge/v1/claim"
    remote_heartbeat_endpoint: str = "/bridge/v1/heartbeat"
    remote_logs_endpoint: str = "/bridge/v1/events/batch"
    remote_sync_endpoint: str = "/bridge/v1/credentials/sync"
    remote_commands_wait_endpoint: str = "/bridge/v1/commands/wait"
    remote_command_result_endpoint: str = "/bridge/v1/commands/{id}/result"
    remote_users_endpoint: str = "/bridge/v1/credentials/sync"  # Legacy alias
    remote_qrcodes_endpoint: str = "/bridge/v1/credentials/sync"  # Legacy alias
    site_id: str = "SITE-01"
    site_code: str = ""
    bridge_id: str = "GUVENLIK-PC-01"
    api_token: str = ""
    card_uid_format: str = "decimal_le"
    app_version: str = "2.1.0-f3"

    # Offline signed QR verification secret (legacy shared secret; disabled by default in F3)
    legacy_shared_qr_enabled: bool = False
    offline_qr_secret: str = "CHANGE-ME-SHARED-HMAC-SECRET"
    offline_qr_prefix: str = "GUDE"

    # Sync & reconciliation intervals (seconds)
    log_sync_interval_sec: int = 10
    user_pull_interval_sec: int = 30
    heartbeat_interval_sec: int = 60
    command_wait_timeout_sec: int = 25
    reconcile_on_connect: bool = True
    device_cmd_timeout_sec: float = 10.0

    # Paths
    db_path: str = str(BASE_DIR / "sc500_bridge.db")
    photos_dir: str = str(BASE_DIR / "photos")

    # TLS options (always keeps CERT_REQUIRED + check_hostname=True)
    tls_relax_x509_strict: bool = False
    tls_ca_bundle: str = ""


def _serialize_config_for_disk(cfg: BridgeConfig) -> dict:
    data = asdict(cfg)
    raw_tok = str(data.get("api_token") or "")
    if raw_tok and raw_tok not in _PLACEHOLDER_TOKENS and not raw_tok.startswith(DPAPI_LM_PREFIX):
        if raw_tok.startswith(DPAPI_PREFIX):
            raw_tok = unprotect_secret(raw_tok)
        data["api_token"] = protect_secret(raw_tok, machine_scope=True)
    return data


def load_config(path: Path = CONFIG_PATH) -> BridgeConfig:
    cfg = BridgeConfig()
    should_migrate_dpapi = False
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        for k, v in raw.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        disk_token = str(raw.get("api_token") or "")
        if disk_token.startswith(DPAPI_LM_PREFIX):
            cfg.api_token = unprotect_secret(disk_token)
        elif disk_token.startswith(DPAPI_PREFIX):
            cfg.api_token = unprotect_secret(disk_token)
            if is_dpapi_supported():
                # Auto-migrate legacy CurrentUser DPAPI blob to LocalMachine scope.
                should_migrate_dpapi = True
        elif disk_token and disk_token not in _PLACEHOLDER_TOKENS and is_dpapi_supported():
            # Automatically migrate plaintext api_token on disk to DPAPI protection.
            should_migrate_dpapi = True
    else:
        path.write_text(json.dumps(_serialize_config_for_disk(cfg), indent=2, ensure_ascii=False), encoding="utf-8")

    # Optional environment overrides (keep plaintext in memory only)
    env_map = {
        "SC500_WS_PORT": ("ws_port", int),
        "SC500_HTTP_PORT": ("http_port", int),
        "SC500_LOCAL_CTRL_PORT": ("local_ctrl_port", int),
        "SC500_LOCAL_CTRL_ACCEPT_V2": ("local_ctrl_accept_v2", lambda s: s.lower() in ("1", "true", "yes")),
        "GUDE_REMOTE_ENABLED": ("remote_enabled", lambda s: s.lower() in ("1", "true", "yes")),
        "GUDE_REMOTE_API_BASE": ("remote_api_base", str),
        "GUDE_REMOTE_WS_URL": ("remote_ws_url", str),
        "GUDE_API_TOKEN": ("api_token", str),
        "GUDE_OFFLINE_QR_SECRET": ("offline_qr_secret", str),
        "GUDE_CARD_UID_FORMAT": ("card_uid_format", str),
        "GUDE_TLS_RELAX_X509_STRICT": ("tls_relax_x509_strict", lambda s: s.lower() in ("1", "true", "yes")),
        "GUDE_TLS_CA_BUNDLE": ("tls_ca_bundle", str),
    }
    for env_key, (attr, caster) in env_map.items():
        if env_key in os.environ and os.environ[env_key] != "":
            setattr(cfg, attr, caster(os.environ[env_key]))
            if attr == "api_token":
                should_migrate_dpapi = False

    if should_migrate_dpapi:
        save_config(cfg, path)

    Path(cfg.photos_dir).mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: BridgeConfig, path: Path = CONFIG_PATH):
    path.write_text(json.dumps(_serialize_config_for_disk(cfg), indent=2, ensure_ascii=False), encoding="utf-8")

