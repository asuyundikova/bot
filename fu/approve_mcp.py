"""MCP-сервер подтверждений для Claude Code (--permission-prompt-tool mcp__fu__approve).

Когда ассистенту нужно действие вне разрешённого списка (команда терминала, запись файла), Claude Code вызывает
этот инструмент. Он присылает Аиде в Telegram точную команду с кнопками и ждёт ответа (бот пишет его в state.db).
Протокол: JSON-RPC 2.0 по stdin/stdout (MCP stdio).
"""
from __future__ import annotations

import json
import sys
import time

from . import db, tg
from .config import CFG

WAIT_SEC = 15 * 60

TOOL = {
    "name": "approve",
    "description": "Ask Aida in Telegram to approve a tool call. Returns allow/deny.",
    "inputSchema": {"type": "object", "properties": {
        "tool_name": {"type": "string"}, "input": {"type": "object"}, "tool_use_id": {"type": "string"}},
        "required": ["tool_name", "input"]},
}


def describe(tool: str, inp: dict) -> str:
    if tool == "Bash":
        return f"<b>Команда:</b>\n<pre>{tg.esc(str(inp.get('command', ''))[:2500])}</pre>" + (
            f"\n{tg.esc(inp.get('description', ''))}" if inp.get("description") else "")
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        body = inp.get("content") or inp.get("new_string") or json.dumps(inp.get("edits", ""), ensure_ascii=False)
        return (f"<b>{tool}</b> файла <code>{tg.esc(str(inp.get('file_path', '')))}</code>\n"
                f"<pre>{tg.esc(str(body)[:1800])}</pre>")
    return f"<b>{tg.esc(tool)}</b>\n<pre>{tg.esc(json.dumps(inp, ensure_ascii=False)[:2000])}</pre>"


def decide(tool: str, inp: dict, wait: int = WAIT_SEC, poll: float = 1.0) -> dict:
    if (db.kv_get("approve_all_until", 0) or 0) > time.time():
        return {"behavior": "allow", "updatedInput": inp}
    n = (db.kv_get("approval_n", 0) or 0) + 1
    db.kv_set("approval_n", n)
    db.kv_set(f"approval:{n}", {"status": "pending", "tool": tool})
    try:
        tg.send("🔐 <b>Разрешить?</b>\n" + describe(tool, inp),
                [[{"text": "✅ Разрешить", "callback_data": f"p:yes:{n}"},
                  {"text": "❌ Нет", "callback_data": f"p:no:{n}"}],
                 [{"text": "✅ Разрешать всё 30 минут", "callback_data": f"p:all:{n}"}]])
    except Exception as e:  # без Telegram не разрешаем ничего
        sys.stderr.write(f"approve_mcp telegram: {e}\n")
        db.kv_set(f"approval:{n}", {"status": "no", "tool": tool})
        return {"behavior": "deny", "message": "Не смогла спросить Аиду в Telegram — действие не выполнено."}
    deadline = time.time() + wait
    while time.time() < deadline:
        st = (db.kv_get(f"approval:{n}", {}) or {}).get("status")
        if st in ("yes", "all"):
            return {"behavior": "allow", "updatedInput": inp}
        if st == "no":
            return {"behavior": "deny", "message": "Аида отказала в этом действии. Не повторяй его, предложи другой путь."}
        time.sleep(poll)
    db.kv_set(f"approval:{n}", {"status": "timeout", "tool": tool})
    return {"behavior": "deny", "message": "Аида не ответила за 15 минут — действие не выполнено."}


def answer(n: int, choice: str) -> str:
    """Вызывается ботом по кнопке."""
    cur = db.kv_get(f"approval:{n}", {}) or {}
    if cur.get("status") != "pending":
        return "Уже неактуально"
    db.kv_set(f"approval:{n}", {**cur, "status": choice})
    if choice == "all":
        db.kv_set("approve_all_until", time.time() + 30 * 60)
        return "✅ Разрешено. 30 минут разрешаю всё без вопросов."
    return "✅ Разрешено" if choice == "yes" else "❌ Отказано"


def _reply(id_, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    if error:
        msg["error"] = {"code": -32000, "message": error}
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req: dict):
    method, id_ = req.get("method"), req.get("id")
    if method == "initialize":
        return _reply(id_, {"protocolVersion": req.get("params", {}).get("protocolVersion", "2024-11-05"),
                            "capabilities": {"tools": {}}, "serverInfo": {"name": "fu", "version": "1.0"}})
    if method == "tools/list":
        return _reply(id_, {"tools": [TOOL]})
    if method == "tools/call":
        args = req.get("params", {}).get("arguments", {}) or {}
        res = decide(args.get("tool_name", "?"), args.get("input", {}) or {})
        return _reply(id_, {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]})
    if id_ is not None and method not in ("notifications/initialized",):
        if method == "ping":
            return _reply(id_, {})
        return _reply(id_, error=f"unknown method {method}")


def main():
    CFG.ensure_dirs()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except Exception as e:  # сервер не должен падать от одного запроса
            sys.stderr.write(f"approve_mcp: {e}\n")


if __name__ == "__main__":
    main()
