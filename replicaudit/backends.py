"""Model backends.

Every call has a stable *key* (e.g. "rebuild/T1c3/attempt1").  Live backends
ignore the key; the LoggingBackend wrapper saves each answer under that key so
any run can later be replayed exactly with ReplayBackend.
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse
from pathlib import Path


class Backend:
    name = "base"
    external = False   # True when prompts leave this machine
    code_chars = 60000  # how much of the authors' code fits into one prompt

    def complete(self, key: str, system: str, user: str) -> str:  # pragma: no cover
        raise NotImplementedError


class AnthropicBackend(Backend):
    """Claude through the Anthropic API (needs ANTHROPIC_API_KEY)."""

    name = "anthropic"
    external = True

    def __init__(self, model: str | None = None, max_tokens: int = 8000):
        import anthropic  # imported lazily so other backends work without it

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("REPLICAUDIT_MODEL", "claude-sonnet-5-5")
        self.max_tokens = max_tokens

    def complete(self, key, system, user):
        msg = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


class OpenAICompatBackend(Backend):
    """Any OpenAI-compatible server, e.g. a free local model in Ollama:
    base_url=http://localhost:11434/v1, model=qwen2.5-coder:32b
    """

    name = "openai"

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None):
        from openai import OpenAI

        self.client = OpenAI(
            base_url=base_url or os.environ.get("OPENAI_BASE_URL", "http://localhost:11434/v1"),
            api_key=api_key or os.environ.get("OPENAI_API_KEY", "ollama"),
            timeout=float(os.environ.get("LLM_TIMEOUT", 600)), max_retries=0,
        )
        self.model = model
        host = urllib.parse.urlparse(str(self.client.base_url)).hostname or ""
        self.external = host not in ("localhost", "127.0.0.1", "::1")
        if not self.external:  # a small model on this machine: a longer prompt is cut without warning, and slow to read
            self.code_chars = int(os.environ.get("LLM_CODE_CHARS", 14000))

    def complete(self, key, system, user):
        # The first answer is the most likely one. A retry must be able to differ, or a small model repeats its mistake.
        again = re.search(r"/attempt([2-9]|\d{2,})$", key)
        r = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.5 if again else 0, seed=int(again.group(1)) if again else 1,
            max_tokens=int(os.environ.get("LLM_MAX_TOKENS", 4000)),
        )
        return r.choices[0].message.content or ""


class MissingFixture(KeyError):
    pass


def key_to_filename(key: str) -> str:
    return key.replace("/", "__") + ".txt"


class ReplayBackend(Backend):
    """Answers from saved files: <dir>/<key with / -> __>.txt"""

    name = "replay"

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def complete(self, key, system, user):
        f = self.dir / key_to_filename(key)
        if not f.exists():
            raise MissingFixture(key)
        return f.read_text(encoding="utf-8")


class LoggingBackend(Backend):
    """Wraps a backend and saves every prompt and answer to the run folder."""

    def __init__(self, inner: Backend, log_dir: str | Path):
        self.inner = inner
        self.name = inner.name
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.external = inner.external
        self.code_chars = inner.code_chars
        self.calls = 0
        self.usage = {"prompt_characters": 0, "answer_characters": 0, "seconds": 0.0}

    def complete(self, key, system, user):
        self.calls += 1
        (self.log_dir / ("PROMPT__" + key_to_filename(key))).write_text(
            "### SYSTEM\n" + system + "\n\n### USER\n" + user, encoding="utf-8"
        )
        t0 = time.time()
        out = self.inner.complete(key, system, user)
        self.usage["prompt_characters"] += len(system) + len(user)
        self.usage["answer_characters"] += len(out)
        self.usage["seconds"] = round(self.usage["seconds"] + time.time() - t0, 1)
        (self.log_dir / key_to_filename(key)).write_text(out, encoding="utf-8")
        return out


def _ollama_up(url: str) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/").removesuffix("/v1") + "/api/tags", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def make_backend(kind: str, model: str | None = None, fixtures: str | None = None,
                 base_url: str | None = None) -> Backend | None:
    """kind='auto': Claude if ANTHROPIC_API_KEY is set, else a local open-source model served by Ollama
    (free, runs on the same machine) if one is running, else no AI (authors' code and PDF tables only)."""
    if kind == "none":
        return None
    if kind == "auto":
        if os.environ.get("ANTHROPIC_API_KEY"):
            return AnthropicBackend(model)
        url = base_url or os.environ.get("OLLAMA_URL", "http://localhost:11434/v1")
        if _ollama_up(url):
            b = OpenAICompatBackend(model or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b"), url, "ollama")
            b.name = "ollama (open-source, free)"
            return b
        return None
    if kind == "anthropic":
        return AnthropicBackend(model)
    if kind == "openai":
        if not model:
            raise SystemExit("--model is required for the openai backend (e.g. qwen2.5-coder:32b)")
        return OpenAICompatBackend(model, base_url)
    if kind == "replay":
        if not fixtures:
            raise SystemExit("--fixtures is required for the replay backend")
        return ReplayBackend(fixtures)
    raise SystemExit(f"unknown backend {kind!r}")
