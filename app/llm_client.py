"""
Клиент для взаимодействия с GigaChat API.

Реализует паттерны устойчивости (resilience):
- Таймауты для всех HTTP-запросов.
- Повторные попытки (retry) с экспоненциальной задержкой при временных сбоях.
- Контроль срока действия токена доступа и его автоматическое обновление.
- Детальное логирование этапов запроса и ошибок.

Архитектурное решение: retry применяется к временным ошибкам (5xx, таймауты)
и к авторизации. Ошибки клиента (4xx) не ретраятся, кроме 401 (истёкший токен) —
в этом случае токен принудительно обновляется и запрос повторяется один раз.
"""

import time
import uuid
from typing import Optional

import requests

from app.config import (
    GIGACHAT_API_URL,
    GIGACHAT_CHAT_URL,
    GIGACHAT_AUTH_KEY,
    GIGACHAT_MODEL,
    LLM_MAX_ATTEMPTS,
    LLM_TIMEOUT,
)
from app.logger import logger

# Запас времени, чтобы обновить токен ДО фактического истечения (секунды).
# GigaChat выдаёт токен на 30 минут — обновляем за минуту до конца.
TOKEN_REFRESH_MARGIN_SECONDS = 60


class GigaChatClient:
    """Клиент для суммаризации текста через GigaChat API."""

    def __init__(self):
        self.api_url = GIGACHAT_API_URL
        self.chat_url = GIGACHAT_CHAT_URL
        self.auth_key = GIGACHAT_AUTH_KEY
        self.model = GIGACHAT_MODEL
        self.timeout = LLM_TIMEOUT
        self.max_attempts = LLM_MAX_ATTEMPTS
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0

    def _is_token_valid(self) -> bool:
        """
        Проверяет, валиден ли закэшированный токен.

        Токен считается валидным, если он получен и до момента истечения
        (expires_at) остаётся запас времени TOKEN_REFRESH_MARGIN_SECONDS.
        """
        if not self._token:
            return False
        return time.time() < (self._token_expires_at - TOKEN_REFRESH_MARGIN_SECONDS)

    def _fetch_token(self) -> str:
        """
        Запрашивает новый токен доступа у GigaChat с retry.

        GigaChat API v2 ожидает:
        - Authorization Key передаётся как есть в схеме Basic (без дополнительного
          base64-кодирования — это частая ошибка, приводящая к 400 Bad Request).
        - В теле POST-запроса обязателен параметр scope=GIGACHAT_API_PERS.

        При временных сетевых сбоях делает до max_attempts попыток с
        экспоненциальной задержкой.
        """
        headers = {
            "Authorization": f"Basic {self.auth_key}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        data = {"scope": "GIGACHAT_API_PERS"}

        last_error: Optional[Exception] = None
        for attempt in range(self.max_attempts):
            try:
                logger.info(
                    "Получение токена доступа GigaChat (попытка %d/%d)",
                    attempt + 1,
                    self.max_attempts,
                )
                response = requests.post(
                    f"{self.api_url}/oauth",
                    headers=headers,
                    data=data,
                    timeout=self.timeout,
                )
                response.raise_for_status()  # Выбросит HTTPError

                payload = response.json()
                new_token = payload["access_token"]
                # expires_at приходит в unix-time; поддерживаем и секунды, и миллисекунды
                expires_raw = payload.get("expires_at")
                if expires_raw is None:
                    # Если сервер не вернул expires_at — берём с запасом (30 мин)
                    self._token_expires_at = time.time() + 1800
                elif expires_raw > 1e12:  # миллисекунды
                    self._token_expires_at = expires_raw / 1000
                else:  # секунды
                    self._token_expires_at = float(expires_raw)

                self._token = new_token
                logger.info("Токен доступа успешно получен")
                return new_token

            except requests.exceptions.RequestException as e:
                last_error = e
                logger.warning(
                    "Ошибка получения токена (попытка %d/%d): %s",
                    attempt + 1,
                    self.max_attempts,
                    e,
                )
                if attempt < self.max_attempts - 1:
                    sleep_time = 2**attempt
                    logger.info(
                        "Ожидание %d секунд перед повторной попыткой...", sleep_time
                    )
                    time.sleep(sleep_time)

        logger.error(
            "Не удалось получить токен GigaChat после %d попыток", self.max_attempts
        )
        raise RuntimeError("Не удалось получить токен доступа GigaChat") from last_error

    def _get_token(self) -> str:
        """
        Возвращает валидный токен доступа.

        Если текущий токен истёк или отсутствует — запрашивает новый через _fetch_token.
        """
        if self._is_token_valid():
            assert (
                self._token is not None
            )  # Pylance: _is_token_valid гарантирует непустоту
            return self._token
        return self._fetch_token()

    def _make_request_with_retry(self, payload: dict) -> dict:
        """
        Выполняет запрос к chat/completions с retry и обновлением токена при 401.

        Логика обработки ответов:
        1. 401 Unauthorized — токен истёк/невалиден: сбрасываем, получаем новый,
           повторяем запрос один раз.
        2. Прочие 4xx — ошибка клиента, повторный запрос не поможет, пробрасываем.
        3. 5xx — временный сбой сервера, идём в retry с экспоненциальной задержкой.
        4. 2xx — успех, возвращаем JSON.
        """
        token = self._get_token()
        token_refreshed = False

        for attempt in range(self.max_attempts):
            try:
                logger.info(
                    "Отправка запроса к GigaChat (попытка %d/%d)",
                    attempt + 1,
                    self.max_attempts,
                )
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                }
                response = requests.post(
                    f"{self.chat_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                )

                # 1. 401 — токен истёк: обновляем один раз и повторяем
                if response.status_code == 401 and not token_refreshed:
                    logger.warning("Получен 401 — принудительное обновление токена")
                    self._token = None
                    token = self._fetch_token()
                    token_refreshed = True
                    continue  # Переходим к следующей итерации

                # 2. Прочие 4xx — ошибка клиента, retry не поможет
                if 400 <= response.status_code < 500:
                    logger.error("Ошибка клиента (4xx): %s", response.text)
                    response.raise_for_status()  # Выбросит HTTPError

                # 3. 5xx — временный сбой, идём в retry
                if response.status_code >= 500:
                    logger.warning("Ошибка сервера (5xx): %s", response.text)
                    if attempt < self.max_attempts - 1:
                        sleep_time = 2**attempt
                        logger.info(
                            "Ожидание %d секунд перед повторной попыткой...", sleep_time
                        )
                        time.sleep(sleep_time)
                    continue  # Переходим к следующей итерации

                # 4. Успех (2xx)
                logger.info("Запрос к GigaChat успешно выполнен")
                return response.json()

            except requests.exceptions.Timeout:
                logger.warning("Таймаут запроса к GigaChat (попытка %d)", attempt + 1)
            except requests.exceptions.HTTPError:
                # 4xx ошибка — пробрасываем дальше, retry не поможет
                raise
            except requests.exceptions.RequestException as e:
                logger.warning(
                    "Сетевая ошибка при запросе к GigaChat (попытка %d): %s",
                    attempt + 1,
                    e,
                )

            # Экспоненциальная задержка для таймаутов и сетевых ошибок
            if attempt < self.max_attempts - 1:
                sleep_time = 2**attempt
                logger.info(
                    "Ожидание %d секунд перед повторной попыткой...", sleep_time
                )
                time.sleep(sleep_time)

        # Если все попытки исчерпаны
        logger.error("Все %d попыток запроса к GigaChat исчерпаны", self.max_attempts)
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
            Суммаризированный текст (2-3 предложения).

        Raises:
            RuntimeError: при сетевых сбоях и исчерпании попыток.
            ValueError: при пустом или некорректном ответе модели.
        """
        logger.info("Начало суммаризации текста (длина: %d символов)", len(text))

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "Ты полезный ассистент. Твоя задача — сделать краткую, точную и структурированную выжимку из предоставленного текста в 2-3 предложения. Сохраняй ключевые факты, но убирай воду.",
                },
                {"role": "user", "content": text},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.3,  # Низкая температура для детерминированных ответов
        }

        response_data = self._make_request_with_retry(payload)

        # Извлекаем текст из ответа GigaChat с проверкой структуры
        choices = response_data.get("choices", [])
        if not choices:
            raise ValueError("Пустой ответ от GigaChat API")

        content = choices[0].get("message", {}).get("content", "")
        summary = content.strip()
        if not summary:
            raise ValueError("Пустое содержимое ответа от GigaChat API")

        logger.info(
            "Суммаризация успешно завершена (длина результата: %d символов)",
            len(summary),
        )
        return summary
