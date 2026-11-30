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


EXPLAIN_SCHEMA = {"type": "object", "properties": {
    "what": {"type": "string", "description": "Что делает команда, простыми словами по-русски, одно предложение, "
                                              "без терминов (для человека, который не программист)"},
    "changes": {"type": "boolean", "description": "true — что-то меняет/удаляет/устанавливает/перезапускает; "
                                                  "false — только смотрит"}},
    "required": ["what", "changes"]}


def explain(tool: str, inp: dict) -> dict:
    """Короткое объяснение для Аиды. Если модель не ответила быстро — объяснение из описания команды."""
    text = inp.get("command") if tool == "Bash" else json.dumps(inp, ensure_ascii=False)[:1500]
    try:
        from . import llm
        return llm.ask_json(f"Инструмент: {tool}\n{text}\nОписание от автора: {inp.get('description', '')}",
                            EXPLAIN_SCHEMA, model="haiku", timeout=40, retries=0)
    except Exception:
        what = inp.get("description") or ("Изменить файл " + str(inp.get("file_path", "")) if tool != "Bash"
                                           else "Выполнить команду на сервере")
        return {"what": what, "changes": True}


def describe(tool: str, inp: dict, ex: dict | None = None) -> str:
    ex = ex or explain(tool, inp)
    if tool == "Bash":
        tech = str(inp.get("command", ""))[:2000]
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        body = inp.get("content") or inp.get("new_string") or json.dumps(inp.get("edits", ""), ensure_ascii=False)
        tech = f"{tool} {inp.get('file_path', '')}\n{str(body)[:1500]}"
    else:
        tech = f"{tool} {json.dumps(inp, ensure_ascii=False)[:1500]}"
    # объяснение — подсказка; точная команда всегда видна ниже
    risk = ("⚠️ По оценке это <b>изменит</b> что-то на сервере." if ex.get("changes")
            else "👀 По оценке это <b>только просмотр</b>, ничего не меняется.")
    return (f"🔐 <b>Нужно твоё разрешение</b>\n\n<b>Что хочу сделать:</b> {tg.esc(ex.get('what', ''))}\n{risk}\n\n"
            "«Да» — выполню, «Не надо» — не буду и предложу другой путь.\n"
            f"<blockquote expandable>Точная команда:\n{tg.esc(tech)}</blockquote>")


def decide(tool: str, inp: dict, wait: int = WAIT_SEC, poll: float = 1.0) -> dict:
    if (db.kv_get("approve_all_until", 0) or 0) > time.time():
        return {"behavior": "allow", "updatedInput": inp}
    n = (db.kv_get("approval_n", 0) or 0) + 1
    db.kv_set("approval_n", n)
    db.kv_set(f"approval:{n}", {"status": "pending", "tool": tool})
    ex = explain(tool, inp)
    db.kv_set(f"approval:{n}", {"status": "pending", "tool": tool, "what": ex.get("what", "")})
    try:
        tg.send(describe(tool, inp, ex),
                [[{"text": "✅ Да, выполни", "callback_data": f"p:yes:{n}"},
                  {"text": "❌ Не надо", "callback_data": f"p:no:{n}"}],
                 [{"text": "✅ Да, и 30 минут больше не спрашивай", "callback_data": f"p:all:{n}"}]])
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


def pending() -> dict | None:
    """Последний вопрос, который ждёт ответа Аиды."""
    n = db.kv_get("approval_n", 0) or 0
    cur = db.kv_get(f"approval:{n}", {}) or {}
    return cur if cur.get("status") == "pending" else None


def answer(n: int, choice: str) -> str:
    """Вызывается ботом по кнопке."""
    cur = db.kv_get(f"approval:{n}", {}) or {}
    if cur.get("status") != "pending":
        return "Уже неактуально"
    db.kv_set(f"approval:{n}", {**cur, "status": choice})
    if choice == "all":
        db.kv_set("approve_all_until", time.time() + 30 * 60)
        return "✅ Выполняю. Следующие 30 минут не буду спрашивать."
    return "✅ Выполняю" if choice == "yes" else "❌ Не буду"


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
