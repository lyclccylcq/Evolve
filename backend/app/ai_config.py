"""Account-owned AI configuration. Only an authenticated ciphertext is persisted."""
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from . import db, services as svc

SETTING = "ai_provider_v1"
PROTOCOLS = ("responses", "chat_completions")


class AIConfigError(Exception):
    def __init__(self, message, code="ai_configuration_required", status=409, *, diagnosis=None):
        super().__init__(message)
        self.code = code
        self.status = status
        # 保留旧版 code，通过固定标识细分原因。
        self.diagnosis = diagnosis or code


@dataclass(frozen=True)
class Config:
    base_url: str
    model: str
    protocol: str
    api_key: str = field(repr=False)
    vision: bool = False

    def public(self):
        return {"configured": True, "available": True, "base_url": self.base_url,
                "model": self.model, "protocol": self.protocol, "vision": self.vision,
                "api_key_saved": True, "message": "已配置个人 AI API"}


def account_scope():
    current = Path(db.current_path()).resolve()
    # Logical identity survives moving the whole data directory; owner is not a member filename.
    identity = "owner" if current == Path(db.DB_PATH).resolve() else "member:" + current.name
    return hashlib.sha256(identity.encode()).hexdigest()


def cipher():
    raw = os.environ.get("EVOLVE_AI_CONFIG_KEYS", "")
    try:
        keys = [Fernet(k.strip().encode()) for k in raw.split(",") if k.strip()]
        if not keys:
            raise ValueError()
        return MultiFernet(keys)
    except (ValueError, TypeError):
        raise AIConfigError("AI 配置服务暂不可用，请联系服务维护者", "ai_storage_unavailable", 503) from None


def normalize_url(value):
    from .ai_transport import check_public_ip
    try:
        if not isinstance(value, str) or len(value) > 500 or any(c.isspace() for c in value) or "\\" in value:
            raise ValueError()
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").rstrip(".").encode("idna").decode().lower()
        port = parsed.port
        if (parsed.scheme != "https" or not host or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or port is not None and not 1 <= port <= 65535):
            raise ValueError()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
            raise ValueError()
        import ipaddress
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not all(c.isalnum() or c in ".-" for c in host) or "." not in host:
                raise ValueError()
        else:
            check_public_ip(host)
        path = parsed.path.rstrip("/")
        if "%" in path or "//" in path or any(p in (".", "..") for p in path.split("/")):
            raise ValueError()
        if path.endswith(("/responses", "/chat/completions", "/models")):
            raise AIConfigError("请填写 API 根地址，不要包含 /responses 或 /chat/completions", "ai_invalid_endpoint", 400)
        netloc = ("[" + host + "]") if ":" in host else host
        if port and port != 443:
            netloc += ":" + str(port)
        return urlunsplit(("https", netloc, path + "/", "", ""))
    except AIConfigError:
        raise
    except (ValueError, UnicodeError):
        raise AIConfigError("API 地址需为公网 HTTPS 根地址，不能包含账号、查询参数或本机/内网地址", "ai_invalid_endpoint", 400) from None


def current():
    encoded = svc.get_setting(SETTING)
    if not encoded:
        raise AIConfigError("请先在「AI 设置」配置自己的 API 地址、Key 和模型")
    try:
        payload = json.loads(cipher().decrypt(encoded.encode()))
        if payload["version"] != 1 or payload["account"] != account_scope():
            raise ValueError()
        return build(payload["config"], stored=True)
    except AIConfigError:
        raise
    except (InvalidToken, ValueError, TypeError, KeyError):
        raise AIConfigError("个人 AI 配置暂时无法读取，请联系维护者或重新配置", "ai_storage_unavailable", 503) from None


def public_status():
    if not svc.get_setting(SETTING):
        try:
            cipher()
        except AIConfigError as error:
            return {"configured": False, "available": False, "api_key_saved": False, "message": str(error),
                    "diagnosis": error.diagnosis}
        return {"configured": False, "available": True, "api_key_saved": False,
                "message": "尚未配置个人 AI API"}
    try:
        return current().public()
    except AIConfigError as error:
        return {"configured": True, "available": False, "api_key_saved": True, "message": str(error),
                "diagnosis": error.diagnosis}


def build(data, *, stored=False):
    cipher()  # Fail closed before any test request if secure storage is not provisioned.
    url = normalize_url(data.get("base_url", ""))
    model = data.get("model", "")
    protocol = data.get("protocol", "responses")
    key = data.get("api_key") or ""
    if not isinstance(model, str) or not model.strip() or len(model) > 150 or any(ord(c) < 32 for c in model):
        raise AIConfigError("请填写有效的模型名", "ai_invalid_config", 400)
    if protocol not in PROTOCOLS or type(data.get("vision", False)) is not bool:
        raise AIConfigError("请选择支持的接口类型和图片能力", "ai_invalid_config", 400)
    if not isinstance(key, str) or len(key) > 2048 or any(not 33 <= ord(c) <= 126 for c in key):
        raise AIConfigError("请填写有效的 API Key", "ai_invalid_config", 400)
    if not key:
        if stored:
            raise ValueError()
        old = current()
        if old.base_url != url:
            raise AIConfigError("更换 API 地址时，请重新填写该服务的 Key", "ai_key_required", 400)
        key = old.api_key
    return Config(url, model.strip(), protocol, key, data.get("vision", False))


def save(config):
    data = {"base_url": config.base_url, "model": config.model, "protocol": config.protocol,
            "api_key": config.api_key, "vision": config.vision}
    payload = {"version": 1, "account": account_scope(), "config": data}
    encrypted = cipher().encrypt(json.dumps(payload, separators=(",", ":")).encode()).decode()
    svc.set_setting(SETTING, encrypted)
    return config.public()


def delete():
    with db.connect() as conn:
        conn.execute("DELETE FROM app_setting WHERE key=?", (SETTING,))
    return {**public_status(), "message": "已删除个人 AI 配置，训练记录保留"}
