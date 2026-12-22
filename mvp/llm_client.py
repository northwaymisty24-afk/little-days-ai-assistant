from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from uuid import uuid4
from urllib.parse import urlsplit


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Never forward an Authorization header or user information to a new URL.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_GENERIC_FIELDS = (
    "LLM_PROVIDER", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL",
    "LLM_FALLBACK_MODEL", "LLM_EXTRA_BODY",
)


def _generic_profile() -> bool:
    return any(name in os.environ for name in _GENERIC_FIELDS)


def configured_api_key() -> str:
    # Treat a generic profile as a unit: never pair a legacy key with a new URL.
    name = "LLM_API_KEY" if _generic_profile() else "OPENCODE_API_KEY"
    return os.environ.get(name, "").strip()


class OpenCodeGoClient:
    """OpenAI-compatible transport; the legacy class name remains for compatibility.

    The model profile is configured by the server operator, never a web caller.
    """

    def __init__(self) -> None:
        generic = _generic_profile()
        self.provider = os.environ.get("LLM_PROVIDER", "custom") if generic else "opencode"
        if generic:
            self.base_url = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
            self.primary_model = os.environ.get("LLM_MODEL", "").strip()
            self.fallback_model = os.environ.get("LLM_FALLBACK_MODEL", "").strip()
        else:
            self.base_url = os.environ.get("OPENCODE_GO_BASE_URL",
                "https://opencode.ai/inference/go/openai/v1").rstrip("/")
            self.primary_model = os.environ.get("OPENCODE_GO_MODEL", "hy4-flash-free")
            self.fallback_model = os.environ.get("OPENCODE_GO_FALLBACK_MODEL", "longcat-2.5-free")
        self.api_key = configured_api_key()
        if not self.api_key or not self.base_url or not self.primary_model:
            raise RuntimeError("Real model requires API key, base URL and primary model in the same profile")
        url = urlsplit(self.base_url)
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or (url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}))
                or url.path.endswith("/chat/completions")):
            raise RuntimeError("Model base URL must be HTTPS (HTTP only on loopback), without credentials, query or /chat/completions")
        self.extra_body: dict = {}
        if generic:
            try:
                self.extra_body = json.loads(os.environ.get("LLM_EXTRA_BODY", "{}") or "{}")
            except ValueError:
                raise RuntimeError("LLM_EXTRA_BODY must be a JSON object") from None
            reserved = {"messages", "model", "temperature", "max_tokens", "stream", "n", "tools", "tool_choice"}
            if not isinstance(self.extra_body, dict) or reserved.intersection(self.extra_body):
                raise RuntimeError("LLM_EXTRA_BODY must be a JSON object without reserved request fields")
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )

    @property
    def models(self) -> list[str]:
        values = [self.primary_model]
        if self.fallback_model and self.fallback_model not in values:
            values.append(self.fallback_model)
        return values

    def complete(
        self,
        messages: list[dict],
        *,
        model: str,
        session_id: str | None = None,
        temperature: float = 0,
        max_tokens: int = 4000,
        reasoning_effort: str | None = None,
    ) -> dict:
        payload: dict = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        payload.update(self.extra_body)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "task-life-ai-assistant/1.0",
        }
        if self.provider == "opencode":
            headers["x-opencode-session"] = session_id or str(uuid4())
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Provider responses can echo input or credentials. Do not expose them.
            hint = {
                401: "check API key, endpoint region and billing plan",
                403: "check model access or quota / free-quota-only settings",
                429: "rate limit or quota reached",
            }.get(exc.code, "provider rejected request")
            raise RuntimeError(f"Model API HTTP {exc.code}: {hint}") from None
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError("Model API connection or timeout failure") from None

        choice = body["choices"][0]
        return {
            "model": body.get("model", model),
            "content": (choice["message"].get("content") or "").strip(),
            "finish_reason": choice.get("finish_reason"),
            "usage": body.get("usage", {}),
        }


def build_client_or_none() -> OpenCodeGoClient | None:
    if os.environ.get("LLM_MODE", "").strip().lower() == "mock":
        return None
    if not configured_api_key():
        if os.environ.get("LLM_MODE", "").strip().lower() in {"opencode", "live", "api"}:
            raise RuntimeError("Real model mode requires LLM_API_KEY (or legacy OPENCODE_API_KEY); refusing silent mock fallback")
        return None
    return OpenCodeGoClient()

