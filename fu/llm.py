"""Вызов Claude Code в headless-режиме (подписка на VPS) со строгой JSON-схемой ответа."""
from __future__ import annotations

import json
import logging
import subprocess
import tempfile

from .config import CFG

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def ask_json(prompt: str, schema: dict, system: str | None = None, model: str | None = None,
             timeout: int | None = None, retries: int = 1, allowed_tools: list[str] | None = None,
             disallowed_tools: list[str] | None = None, max_turns: int | None = None) -> dict:
    """Отдаёт prompt в `claude -p`, возвращает dict по схеме.
    По умолчанию инструментов нет. allowed_tools — только MCP-инструменты (например, поиск в Reelly и чтение CRM):
    встроенные (файлы, терминал, веб) остаются выключенными всегда."""
    cmd = [
        CFG.claude_bin, "-p",
        "--output-format", "json",
        "--tools", "",
        "--no-session-persistence",
        "--model", model or CFG.claude_model,
        "--json-schema", json.dumps(schema, ensure_ascii=False),
    ]
    if allowed_tools:
        cmd += ["--allowedTools", *allowed_tools]
        if disallowed_tools:
            cmd += ["--disallowedTools", *disallowed_tools]
        cmd += ["--max-turns", str(max_turns or 15)]
    else:
        cmd += ["--strict-mcp-config"]  # без MCP вообще
    if system:
        cmd += ["--append-system-prompt", system]
    last_err = None
    for attempt in range(retries + 1):
        # пустая рабочая папка: агент не подхватит чужие CLAUDE.md
        with tempfile.TemporaryDirectory(prefix="fu-llm-") as tmp:
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                      timeout=timeout or CFG.claude_timeout, cwd=tmp)
            except subprocess.TimeoutExpired:
                last_err = "timeout"
                continue
        if proc.returncode != 0:
            last_err = (proc.stderr or proc.stdout)[-800:]
            log.warning("claude exit %s: %s", proc.returncode, last_err)
            continue
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            last_err = "bad json: " + proc.stdout[-400:]
            continue
        if data.get("is_error"):
            last_err = str(data.get("result"))[-400:]
            continue
        out = data.get("structured_output")
        if isinstance(out, dict):
            return out
        try:
            return json.loads(data.get("result") or "")
        except (json.JSONDecodeError, TypeError):
            last_err = "no structured_output"
    raise LLMError(f"claude failed after {retries + 1} attempts: {last_err}")
