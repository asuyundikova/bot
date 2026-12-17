"""Настройки из .env (лежит рядом с репозиторием, в git не попадает)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


_load_dotenv(ROOT / ".env")


def _list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [x.strip() for x in raw.split(",") if x.strip()]


@dataclass
class Config:
    # Telegram: отдельный бот для follow-up и чат Аиды
    tg_token: str = os.environ.get("FU_TG_TOKEN", "")
    tg_leads_token: str = os.environ.get("FU_TG_LEADS_TOKEN", "")  # бот Aida Leads: карточки клиентов
    tg_owner_id: int = int(os.environ.get("FU_TG_OWNER_ID", "0") or 0)

    # Google
    google_sa_json: str = os.environ.get("FU_GOOGLE_SA_JSON", str(ROOT / "secrets" / "google-sa.json"))
    contacts_sheet_id: str = os.environ.get("FU_CONTACTS_SHEET_ID", "")
    leads_sheet_id: str = os.environ.get("FU_LEADS_SHEET_ID", "")
    leads_worksheet: str = os.environ.get("FU_LEADS_WORKSHEET", "")  # пусто = первый лист

    # LLM через Claude Code (подписка)
    claude_bin: str = os.environ.get("FU_CLAUDE_BIN", "claude")
    claude_model: str = os.environ.get("FU_CLAUDE_MODEL", "sonnet")
    claude_timeout: int = int(os.environ.get("FU_CLAUDE_TIMEOUT", "240"))

    # Westcore CRM (MCP-коннектор Claude Code на сервере)
    crm_enabled: bool = os.environ.get("FU_CRM_ENABLED", "0") == "1"
    crm_tool_prefix: str = os.environ.get("FU_CRM_TOOL_PREFIX", "mcp__westcore__")
    crm_model: str = os.environ.get("FU_CRM_MODEL", "haiku")  # только вызывает инструмент — хватает быстрой модели
    crm_new_lead_days: int = int(os.environ.get("FU_CRM_NEW_LEAD_DAYS", "60"))

    # WhatsApp-мост (только чтение): wa/bridge.mjs
    wa_enabled: bool = os.environ.get("FU_WA_ENABLED", "0") == "1"
    wa_phone2: str = os.environ.get("FU_WA_PHONE2", "")  # второй номер WhatsApp (мост followup-wa2), пусто — нет
    wa_history_days: int = int(os.environ.get("FU_WA_HISTORY_DAYS", "365"))

    # Помощник в реальном времени
    copilot_mode: str = os.environ.get("FU_COPILOT_MODE", "auto")  # auto | manual | off
    copilot_model: str = os.environ.get("FU_COPILOT_MODEL", "sonnet")
    copilot_delay: int = int(os.environ.get("FU_COPILOT_DELAY", "75"))  # сек: ждём, пока клиент допишет
    copilot_timeout: int = int(os.environ.get("FU_COPILOT_TIMEOUT", "420"))
    reelly_server: str = os.environ.get("FU_REELLY_SERVER", "")  # имя MCP-сервера Reelly, напр. mcp__reelly
    # Ассистент (голос/текст -> Claude Code с полными правами и подтверждениями)
    assistant_model: str = os.environ.get("FU_ASSISTANT_MODEL", "sonnet")
    assistant_timeout: int = int(os.environ.get("FU_ASSISTANT_TIMEOUT", "3600"))
    kb_model: str = os.environ.get("FU_KB_MODEL", "sonnet")
    kb_timeout: int = int(os.environ.get("FU_KB_TIMEOUT", "2400"))
    stt_model: str = os.environ.get("FU_STT_MODEL", "small")  # faster-whisper: base / small / medium
    # Отправка через мост — только после двойного подтверждения в Telegram
    wa_send: bool = os.environ.get("FU_WA_SEND", "0") == "1"

    # Автоответ знакомым агентам на простые запросы материалов (проект понятен, файлы найдены). 0 — только с «ок»
    agent_auto: bool = os.environ.get("FU_AGENT_AUTO", "1") == "1"
    agent_auto_daily: int = int(os.environ.get("FU_AGENT_AUTO_DAILY", "15"))

    # Почта для рассылки агентствам (корпоративный ящик; пароль приложения — только в .env)
    mail_user: str = os.environ.get("FU_MAIL_USER", "")
    mail_pass: str = os.environ.get("FU_MAIL_PASS", "")
    mail_host: str = os.environ.get("FU_MAIL_HOST", "smtp.office365.com")
    mail_port: int = int(os.environ.get("FU_MAIL_PORT", "587"))
    mail_from_name: str = os.environ.get("FU_MAIL_FROM_NAME", "Aida Suyundikova")

    # Правила follow-up (жёсткие, проверяются кодом)
    min_days_between: int = int(os.environ.get("FU_MIN_DAYS", "7"))
    batch_size: int = int(os.environ.get("FU_BATCH", "10"))
    max_followups_without_reply: int = int(os.environ.get("FU_MAX_NO_REPLY", "4"))
    require_checked: bool = os.environ.get("FU_REQUIRE_CHECKED", "1") == "1"

    # WhatsApp
    default_country_code: str = os.environ.get("FU_DEFAULT_CC", "971")
    my_names: list[str] = field(default_factory=lambda: _list("FU_MY_NAMES"))  # как Аида подписана в экспортах

    # Новости
    news_channels: list[str] = field(default_factory=lambda: _list("FU_NEWS_CHANNELS"))
    news_keep_days: int = int(os.environ.get("FU_NEWS_KEEP_DAYS", "45"))

    tz: str = os.environ.get("FU_TZ", "Asia/Dubai")

    # Пути
    data_dir: Path = ROOT / "data"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def chats_dir(self) -> Path:
        return self.data_dir / "chats"

    @property
    def news_dir(self) -> Path:
        return self.data_dir / "news"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "state.db"

    @property
    def sources_path(self) -> Path:
        return ROOT / "sources.txt"

    @property
    def rules_path(self) -> Path:
        return ROOT / "rules.md"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.inbox_dir, self.chats_dir, self.news_dir, self.news_dir / "raw"):
            d.mkdir(parents=True, exist_ok=True)


CFG = Config()
