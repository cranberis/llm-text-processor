"""
Модуль кеширования ответов LLM.

Реализует in-memory кеш с поддержкой TTL (Time To Live).
Позволяет избежать повторных дорогостоящих вызовов API для одинаковых запросов.
"""
import hashlib
import time
from typing import Any, Optional

from app.config import CACHE_TTL_SECONDS
from app.logger import logger


class InMemoryCache:
    """Простой in-memory кеш с поддержкой времени жизни (TTL)."""

    def __init__(self, ttl_seconds: int = CACHE_TTL_SECONDS):
        self._cache: dict[str, dict[str, Any]] = {}
        self.ttl_seconds = ttl_seconds
        logger.info("Инициализирован InMemoryCache с TTL=%d сек.", self.ttl_seconds)

    @staticmethod
    def generate_key(text: str, max_tokens: int) -> str:
        """
        Генерирует уникальный хеш-ключ для параметров запроса.
        Используем MD5, так как нам нужна только скорость и детерминированность,
        а не криптографическая стойкость.
        """
        payload = f"{text.strip()}|{max_tokens}"
        return hashlib.md5(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[str]:
        """
        Получает значение из кеша, если оно существует и не устарело.
        """
        cached_item = self._cache.get(key)
        
        if cached_item is None:
            logger.debug("Cache MISS: ключ %s не найден", key)
            return None

        # Проверяем, не истекло ли время жизни записи
        if time.time() - cached_item["timestamp"] > self.ttl_seconds:
            logger.debug("Cache MISS: ключ %s устарел (TTL истёк)", key)
            del self._cache[key]  # Очищаем устаревшую запись (ленивая очистка)
            return None

        logger.info("Cache HIT: возвращён результат для ключа %s", key)
        return cached_item["value"]

    def set(self, key: str, value: str) -> None:
        """
        Сохраняет значение в кеш с текущей меткой времени.
        """
        self._cache[key] = {
            "value": value,
            "timestamp": time.time()
        }
        logger.debug("Cache SET: сохранён результат для ключа %s", key)

    def clear(self) -> None:
        """
        Очищает все записи в кеше.
        Используется в тестах для изоляции тестовых сценариев.
        """
        self._cache.clear()
        logger.info("Кеш очищен")
