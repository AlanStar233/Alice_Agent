"""Import built-in adapters so they register themselves."""

from .mock import MockAdapter
from .telegram import TelegramBotAdapter
from .wecom_ai_bot.adapter import WecomAIBotAdapter

__all__ = ["MockAdapter", "TelegramBotAdapter", "WecomAIBotAdapter"]
