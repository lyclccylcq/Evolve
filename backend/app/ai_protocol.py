"""Two explicit API dialects behind Evolve's existing structured-tool seam."""
import copy
import json
import logging
import threading
import time
from collections import defaultdict, deque
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from . import ai_config
from .ai_config import AIConfigError
from .ai_transport import http_client

log = logging.getLogger("evolve.ai_provider")

# Upstream request URLs, exception bodies and credentials never belong in application logs.
for _name in ("httpx", "httpcore", "httpx2", "httpcore2", "openai", "openai._base_client"):
    logging.getLogger(_name).setLevel(logging.WARNING)


def value(item, key, default=None):
    return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)


def has_images(messages):
    for message in messages:
        content = value(message, "content", [])
        if isinstance(content, list) and any(value(p, "type") in ("input_image", "image_url") for p in content):
            return True
    return False


def chat_content(content):
    if not isinstance(content, list):
        return content
    result = []
    for part in content:
        kind = value(part, "type")
        if kind in ("input_text", "output_text", "text"):
            result.append({"type": "text", "text": value(part, "text", "")})
        elif kind == "input_image":
            result.append({"type": "image_url", "image_url": {"url": value(part, "image_url"), "detail": "auto"}})
        elif kind == "image_url":
            result.append(copy.deepcopy(part))
        else:
            raise AIConfigError("所选接口暂不支持这类消息内容", "ai_protocol_error", 502)
    return result


def chat_messages(items):
    result, pending = [], []

    def flush():
        if pending:
            result.append({"role": "assistant", "content": None, "tool_calls": list(pending)})
            pending.clear()

    for item in items:
        raw = value(item, "chat_message")
        kind = value(item, "type")
        if raw is not None:
            flush()
            result.append(copy.deepcopy(raw))
        elif kind == "function_call":
            if not value(item, "bundled", False):
                pending.append({"id": value(item, "call_id"), "type": "function", "function": {
                    "name": value(item, "name"), "arguments": value(item, "arguments")}})
        elif kind == "function_call_output":
            flush()
            result.append({"role": "tool", "tool_call_id": value(item, "call_id"), "content": value(item, "output", "")})
        elif kind == "reasoning":
            # Responses encrypted items are never fabricated into Chat reasoning.
            continue
        else:
            role = value(item, "role", "assistant" if kind == "message" else None)
            if role is None:
                raise AIConfigError("所选接口无法识别消息格式", "ai_protocol_error", 502)
            flush()
            result.append({"role": role, "content": chat_content(value(item, "content", ""))})
    flush()
    return result


def normalize_chat(response):
    try:
        message = response.choices[0].message
        content = message.content or ""
        if not isinstance(content, str):
            raise ValueError()
        raw = {"role": "assistant", "content": content or None}
        reasoning = getattr(message, "reasoning_content", None)
        if isinstance(reasoning, str) and reasoning:
            raw["reasoning_content"] = reasoning
        calls, normalized = getattr(message, "tool_calls", None) or [], []
        seen = set()
        if calls:
            raw["tool_calls"] = []
        for call in calls:
            if call.type != "function" or not call.id or call.id in seen or not call.function.name or not isinstance(call.function.arguments, str):
                raise ValueError()
            seen.add(call.id)
            raw["tool_calls"].append({"id": call.id, "type": "function", "function": {
                "name": call.function.name, "arguments": call.function.arguments}})
            normalized.append(SimpleNamespace(type="function_call", call_id=call.id,
                                              name=call.function.name, arguments=call.function.arguments, bundled=True))
        return SimpleNamespace(output=[SimpleNamespace(type="message", chat_message=raw), *normalized], output_text=content)
    except (AttributeError, IndexError, TypeError, ValueError):
        raise AIConfigError("AI 接口没有返回有效的消息或工具结果", "ai_protocol_error", 502) from None


def create_client(config):
    return OpenAI(api_key=config.api_key, base_url=config.base_url, organization="", project="", max_retries=0,
                  http_client=http_client(config.base_url))


def chat_timeout(remaining: float) -> httpx.Timeout:
    """只给等待回复留更长时间。其他阶段也不能超过本轮剩余时间。"""
    return httpx.Timeout(min(15, remaining), read=remaining)


def response_timeout() -> AIConfigError:
    return AIConfigError("AI 回复超时，请稍后重试", "ai_connection_failed", 502, diagnosis="ai_timeout")


def _timeout_error(cause, started: float) -> AIConfigError:
    # 只记录已知网络阶段和耗时。异常本身可能含地址、请求头或用户消息。
    if isinstance(cause, httpx.ReadTimeout):
        phase, error = "read", response_timeout()
    elif isinstance(cause, httpx.ConnectTimeout):
        phase, error = "connect", AIConfigError("连接 AI 服务超时，可在「AI 设置」里测试连接", "ai_connection_failed", 502,
                                               diagnosis="ai_connect_timeout")
    elif isinstance(cause, httpx.WriteTimeout):
        phase, error = "write", AIConfigError("发送到 AI 服务超时，请稍后重试", "ai_connection_failed", 502,
                                             diagnosis="ai_write_timeout")
    else:
        phase = "pool" if isinstance(cause, httpx.PoolTimeout) else "unknown"
        error = AIConfigError("AI 服务超时，请稍后重试", "ai_connection_failed", 502, diagnosis="ai_timeout")
    log.warning("AI provider timeout (phase=%s, elapsed_ms=%d)", phase, (time.monotonic() - started) * 1000)
    return error


def complete(config, messages, **kwargs):
    if has_images(messages) and not config.vision:
        raise AIConfigError("当前模型未开启图片能力，请在「AI 设置」启用并测试，或使用文字/手动记录", "ai_vision_disabled", 409)
    started = time.monotonic()
    try:
        with create_client(config) as client:
            options = dict(kwargs)
            # DeepSeek 默认开启思考，指定工具会报 400。工具上下文含前一轮记录，
            # 从规划到查询、修正和复核统一关闭思考，不存储或补造历史推理。
            official = urlsplit(config.base_url).netloc == "api.deepseek.com"
            if official and options.get("tools"):
                options.pop("parallel_tool_calls", None)
                if config.protocol == "responses":
                    options["reasoning"] = {"effort": "none"}
                else:
                    options["extra_body"] = {"thinking": {"type": "disabled"}}
            if config.protocol == "responses":
                if not official:
                    options["include"] = ["reasoning.encrypted_content"]
                return client.responses.create(model=config.model, input=messages, store=False, **options)
            if "max_output_tokens" in options:
                options["max_tokens"] = options.pop("max_output_tokens")
            if "tools" in options:
                # Generic compatible services need not support OpenAI strict mode; Evolve still validates every action.
                options["tools"] = [{"type": "function", "function": {
                    k: v for k, v in tool.items() if k not in ("type", "strict")}} for tool in options["tools"]]
            choice = options.get("tool_choice")
            if isinstance(choice, dict) and choice.get("type") == "function":
                options["tool_choice"] = {"type": "function", "function": {"name": choice["name"]}}
            return normalize_chat(client.chat.completions.create(model=config.model, messages=chat_messages(messages), **options))
    except AIConfigError:
        raise
    except APIStatusError as error:
        status = error.status_code
        diagnosis = None
        log.warning("AI provider rejected a request (http_status=%s)", status)
        if status in (401, 403):
            message = "AI 服务拒绝了当前 Key，请检查 Key、模型权限及服务余额"
        elif status == 429:
            message = "AI 服务限流或额度不足，请到服务商处检查后重试"
            diagnosis = "ai_rate_limited"
        elif status == 413 or (status in (400, 422) and error.code in ("context_length_exceeded", "input_too_long")):
            message = "这次请求超过了 AI 的长度限制，请精简内容或分次提问"
            diagnosis = "ai_input_too_long"
        elif status in (408, 504):
            message = "AI 服务响应超时，请稍后重试"
            diagnosis = "ai_timeout"
        elif status in (400, 404, 422):
            message = "AI 服务不支持当前地址、模型或接口参数，请检查接口类型与模型能力"
        else:
            message = "AI 服务暂时不可用，请稍后重试"
        code = "ai_credentials_rejected" if status in (401, 403) else "ai_invalid_provider_config" if status in (400, 404, 422) else "ai_upstream_error"
        raise AIConfigError(message, code, 502, diagnosis=diagnosis) from None
    except (APITimeoutError, APIConnectionError) as error:
        if isinstance(error.__cause__, AIConfigError):
            raise error.__cause__ from None
        if isinstance(error, APITimeoutError):
            raise _timeout_error(error.__cause__, started) from None
        log.warning("AI provider connection failed (%s)", type(error).__name__)
        raise AIConfigError("连接 AI 服务失败，请在「AI 设置」里测试连接", "ai_connection_failed", 502) from None
    except Exception as error:
        log.warning("AI provider request failed (%s)", type(error).__name__)
        raise AIConfigError("AI 接口返回异常，请检查配置或稍后重试", "ai_upstream_error", 502) from None


_probe_lock = threading.Lock()
_probes = defaultdict(deque)
# Synthetic 32-pixel image; never a user photograph.
_PROBE_IMAGE = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAANUlEQVR4nO3QsQ0AMAzDsLT//9yeoCkbeYAN6LzZdZf3x0GSKEmUJEoSJYmSREmiJFGSaMoHo8QBPwYSAhsAAAAASUVORK5CYII="


def probe(config):
    account, now = ai_config.account_scope(), time.monotonic()
    with _probe_lock:
        # Entries are bounded by recent activity rather than retaining every historical account forever.
        for key in list(_probes):
            while _probes[key] and _probes[key][0] < now - 60:
                _probes[key].popleft()
            if not _probes[key]:
                del _probes[key]
        recent = _probes[account]
        if len(recent) >= 5:
            raise AIConfigError("连接测试过于频繁，请一分钟后再试", "ai_test_rate_limited", 429)
        recent.append(now)
    content = [{"type": "input_text", "text": "This is a connection test. Call evolve_connection_check with ok=true. Do not change any data."}]
    if config.vision:
        content.append({"type": "input_image", "image_url": _PROBE_IMAGE})
    tool = {"type": "function", "name": "evolve_connection_check", "description": "Harmless capability test; no data writes.",
            "parameters": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}}
    response = complete(config, [{"role": "user", "content": content}], tools=[tool],
                        tool_choice={"type": "function", "name": tool["name"]}, max_output_tokens=1024, timeout=30)
    try:
        calls = [item for item in response.output if item.type == "function_call"]
        if len(calls) != 1 or calls[0].name != tool["name"]:
            raise ValueError()
        arguments = json.loads(calls[0].arguments)
        if not isinstance(arguments, dict) or set(arguments) != {"ok"} or type(arguments["ok"]) is not bool or not arguments["ok"]:
            raise ValueError()
    except (AttributeError, TypeError, ValueError):
        raise AIConfigError("模型未通过工具调用测试，请使用支持工具调用的模型和接口", "ai_tools_required", 400) from None
    return {"ok": True, "vision": config.vision, "message": "连接与工具调用测试通过" + ("，图片请求已接受" if config.vision else "")}
