"""
Клиент для взаимодействия с GigaChat API.

Реализует паттерны устойчивости (resilience):
- Таймауты для всех HTTP-запросов.
- Повторные попытки (retry) с экспоненциальной задержкой при временных сбоях.
- Детальное логирование этапов запроса и ошибок.

Архитектурное решение: retry применяется ТОЛЬКО к временным ошибкам (5xx, таймауты).
Ошибки клиента (4xx) не ретраятся, так как повторный запрос с теми же данными
не даст другого результата.
"""

import base64
import time
import uuid
from typing import Optional

import requests

from app.config import (
    GIGACHAT_API_URL,
    GIGACHAT_CHAT_URL,
    GIGACHAT_AUTH_KEY,
    GIGACHAT_MODEL,
    LLM_MAX_RETRIES,
    LLM_TIMEOUT,
)
from app.logger import logger


class GigaChatClient:
    """Клиент для суммаризации текста через GigaChat API."""

    def __init__(self):
        self.api_url = GIGACHAT_API_URL
        self.chat_url = GIGACHAT_CHAT_URL
        self.auth_key = GIGACHAT_AUTH_KEY
        self.model = GIGACHAT_MODEL
        self.timeout = LLM_TIMEOUT
        self.max_retries = LLM_MAX_RETRIES
        self._token: Optional[str] = None

    def _get_token(self) -> str:
        """
        Получает или возвращает закэшированный токен доступа.

        GigaChat требует базовую авторизацию для получения токена.
        """
        if self._token:
            return self._token

        logger.info("Получение нового токена доступа GigaChat...")

        # GigaChat требует base64-кодированный ключ авторизации
        auth_b64 = base64.b64encode(self.auth_key.encode("utf-8")).decode("utf-8")

        headers = {
            "Authorization": f"Basic {auth_b64}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }

        try:
            response = requests.post(
                f"{self.api_url}/oauth",
                headers=headers,
                timeout=self.timeout,
            )
            response.raise_for_status()

            # Сохраняем в локальную переменную с явным типом str
            new_token: str = response.json()["access_token"]
            self._token = new_token

            logger.info("Токен доступа успешно получен")
            return new_token

        except requests.exceptions.RequestException as e:
            logger.error("Ошибка при получении токена GigaChat: %s", e)
            raise RuntimeError("Не удалось получить токен доступа GigaChat") from e

    def _make_request_with_retry(self, payload: dict) -> dict:
        """
        Выполняет HTTP-запрос к API с механизмом повторных попыток (retry).

        Retry применяется ТОЛЬКО к временным ошибкам:
        - Таймауты (requests.exceptions.Timeout)
        - Ошибки сервера (5xx)

        Ошибки клиента (4xx) НЕ ретраятся — повторный запрос с теми же данными
        не даст другого результата, поэтому сразу выбрасываем исключение.
        """
        token = self._get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        for attempt in range(self.max_retries):
            try:
                logger.info(
                    "Отправка запроса к GigaChat (попытка %d/%d)",
                    attempt + 1,
                    self.max_retries,
                )

                response = requests.post(
                    f"{self.chat_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                )

                # 1. Проверяем клиентские ошибки (4xx) — retry не поможет, сразу выбрасываем
                if 400 <= response.status_code < 500:
                    logger.error("Ошибка валидации запроса (4xx): %s", response.text)
                    response.raise_for_status()  # Выбросит HTTPError

                # 2. Проверяем ошибки сервера (5xx) — идём в retry
                if response.status_code >= 500:
                    logger.warning("Ошибка сервера (5xx): %s", response.text)
                    if attempt < self.max_retries - 1:
                        sleep_time = 2**attempt
                        logger.info(
                            "Ожидание %d секунд перед повторной попыткой...", sleep_time
                        )
                        time.sleep(sleep_time)
                    continue  # Переходим к следующей итерации

                # 3. Успех (2xx)
                logger.info("Запрос к GigaChat успешно выполнен")
                return response.json()

            except requests.exceptions.Timeout:
                logger.warning("Таймаут запроса к GigaChat (попытка %d)", attempt + 1)
            except requests.exceptions.HTTPError as e:
                # Это 4xx ошибка — retry не поможет, пробрасываем дальше
                logger.error(
                    "Клиентская ошибка HTTP (4xx), retry не применяется: %s", e
                )
                raise
            except requests.exceptions.RequestException as e:
                logger.warning(
                    "Сетевая ошибка при запросе к GigaChat (попытка %d): %s",
                    attempt + 1,
                    e,
                )

            # Экспоненциальная задержка для таймаутов и сетевых ошибок
            if attempt < self.max_retries - 1:
                sleep_time = 2**attempt
                logger.info(
                    "Ожидание %d секунд перед повторной попыткой...", sleep_time
                )
                time.sleep(sleep_time)

        # Если все попытки исчерпаны
        logger.error("Все %d попыток запроса к GigaChat исчерпаны", self.max_retries)
        raise RuntimeError(
            "Не удалось получить ответ от GigaChat после нескольких попыток"
        )

    def summarize(self, text: str, max_tokens: int) -> str:
        """
        Отправляет текст на суммаризацию и возвращает краткое содержание.

        Args:
            text: Исходный текст для обработки.
            max_tokens: Максимальная длина ответа в токенах.

        Returns:
            Суммаризированный текст.
        """
        logger.info("Начало суммаризации текста (длина: %d символов)", len(text))

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "Ты полезный ассистент. Твоя задача — сделать краткую, точную и структурированную выжимку из предоставленного текста. Сохраняй ключевые факты, но убирай воду.",
                },
                {"role": "user", "content": text},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.3,  # Низкая температура для более детерминированных и фактологических ответов
        }

        try:
            response_data = self._make_request_with_retry(payload)

            # Извлекаем текст из ответа GigaChat
            choices = response_data.get("choices", [])
            if not choices:
                raise ValueError("Пустой ответ от GigaChat API")

            summary = choices[0]["message"]["content"].strip()
            logger.info(
                "Суммаризация успешно завершена (длина результата: %d символов)",
                len(summary),
            )

            return summary

        except Exception as e:
            logger.error("Критическая ошибка при суммаризации: %s", e)
            raise
