"""
Модуль кеширования ответов LLM.

Реализует in-memory кеш с поддержкой:
- TTL (Time To Live) — автоматическое истечение записей.
- Ограничения максимального размера (FIFO-вытеснение при переполнении).
- Потокобезопасности (threading.Lock) для работы в пуле потоков FastAPI.
- Учёта модели и версии промпта в ключе кеша — смена модели/промпта
  автоматически инвалидирует старые записи.
"""

import hashlib
import threading
import time
from typing import Any, Optional

from app.config import CACHE_TTL_SECONDS
from app.logger import logger

# Значение по умолчанию для максимального размера кеша.
# При превышении oldest-записи вытесняются по FIFO.
DEFAULT_MAX_SIZE = 1000


class InMemoryCache:
    """In-memory кеш с TTL, ограничением размера и потокобезопасностью."""

    def __init__(
        self,
        ttl_seconds: int = CACHE_TTL_SECONDS,
        max_size: int = DEFAULT_MAX_SIZE,
    ):
        self._cache: dict[str, dict[str, Any]] = {}
        self.ttl_seconds = ttl_seconds
        self.max_size = max_size
        self._lock = threading.Lock()
        logger.info(
            "Инициализирован InMemoryCache с TTL=%d сек., max_size=%d",
            self.ttl_seconds,
            self.max_size,
        )

    @staticmethod
    def generate_key(
        text: str,
        max_tokens: int,
        model: Optional[str] = None,
        prompt_version: Optional[str] = None,
    ) -> str:
        """
        Генерирует уникальный хеш-ключ для параметров запроса.

        Используем MD5, так как нам нужна только скорость и детерминированность,
        а не криптографическая стойкость.

        Аргументы model и prompt_version опциональны для обратной совместимости
        со старыми тестами, но их передача гарантирует, что смена модели или
        промпта автоматически инвалидирует старые записи кеша.
        """
        parts = [text.strip(), str(max_tokens)]
        if model:
            parts.append(model)
        if prompt_version:
            parts.append(prompt_version)
        payload = "|".join(parts)
        return hashlib.md5(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[str]:
        """
        Получает значение из кеша, если оно существует и не устарело.
        Потокобезопасно: вызов обёрнут в threading.Lock.
        """
        with self._lock:
            cached_item = self._cache.get(key)

            if cached_item is None:
                logger.debug("Cache MISS: ключ %s не найден", key)
                return None

            # Проверяем, не истекло ли время жизни записи
            if time.time() - cached_item["timestamp"] > self.ttl_seconds:
                logger.debug("Cache MISS: ключ %s устарел (TTL истёк)", key)
                # Ленивая очистка: удаляем устаревшую запись при обращении к ней
                del self._cache[key]
                return None

            logger.info("Cache HIT: возвращён результат для ключа %s", key)
            return cached_item["value"]

    def set(self, key: str, value: str) -> None:
        """
        Сохраняет значение в кеш с текущей меткой времени.
        При переполнении (len >= max_size) вытесняет oldest-запись по FIFO.
        Потокобезопасно: вызов обёрнут в threading.Lock.
        """
        with self._lock:
            # FIFO-вытеснение: при переполнении удаляем самую старую запись
            # (первую в словаре — Python 3.7+ сохраняет порядок вставки)
            while len(self._cache) >= self.max_size:
                oldest_key = next(iter(self._cache))
                del self._cache[oldest_key]
                logger.debug(
                    "Cache EVICT: вытеснена oldest-запись (ключ %s) при достижении max_size=%d",
                    oldest_key,
                    self.max_size,
                )

            self._cache[key] = {"value": value, "timestamp": time.time()}
            logger.debug("Cache SET: сохранён результат для ключа %s", key)

    def clear(self) -> None:
        """
        Очищает все записи в кеше.
        Потокобезопасно: вызов обёрнут в threading.Lock.
        Используется в тестах для изоляции тестовых сценариев.
        """
        with self._lock:
            self._cache.clear()
            logger.info("Кеш очищен")
