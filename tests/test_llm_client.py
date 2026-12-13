"""
Тесты модуля LLM-клиента (app/llm_client.py).

Используем библиотеку responses для мокирования HTTP-запросов.
Это позволяет тестировать клиент без реальных вызовов к GigaChat API:
- Не тратим токены
- Работаем без интернета
- Можем симулировать любые сценарии (успех, таймаут, ошибка 5xx)
"""
import pytest
import responses
from unittest.mock import patch

from app.llm_client import GigaChatClient
from app.config import GIGACHAT_API_URL


# Базовый URL для мокирования (используем тот же, что в конфиге)
# GIGACHAT_API_URL уже содержит /api/v1, поэтому пути будут:
# {GIGACHAT_API_URL}/oauth и {GIGACHAT_API_URL}/chat/completions
MOCK_API_URL = GIGACHAT_API_URL


class TestGigaChatClientToken:
    """Тесты получения токена авторизации."""

    @responses.activate
    def test_get_token_success(self):
        """Токен должен успешно получаться при корректном ответе API."""
        # Мокируем эндпоинт получения токена
        # Путь: {GIGACHAT_API_URL}/oauth (без дублирования /api/v1)
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token_123", "expires_at": 9999999999},
            status=200,
        )

        client = GigaChatClient()
        token = client._get_token()

        assert token == "mock_token_123"
        assert client._token == "mock_token_123"  # Токен закэширован в клиенте

    @responses.activate
    def test_get_token_raises_on_api_error(self):
        """При ошибке API должно выбрасываться исключение RuntimeError."""
        # Мокируем ответ с ошибкой 500
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"error": "Internal Server Error"},
            status=500,
        )

        client = GigaChatClient()

        with pytest.raises(RuntimeError, match="Не удалось получить токен"):
            client._get_token()


class TestGigaChatClientSummarize:
    """Тесты метода суммаризации."""

    @responses.activate
    def test_summarize_success(self):
        """Успешная суммаризация должна возвращать текст из ответа."""
        # 1. Мокируем получение токена
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # 2. Мокируем запрос к модели
        # Путь: {GIGACHAT_API_URL}/chat/completions (без дублирования /api/v1)
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/chat/completions",
            json={
                "choices": [
                    {
                        "message": {
                            "content": "Краткое содержание тестового текста."
                        }
                    }
                ]
            },
            status=200,
        )

        client = GigaChatClient()
        result = client.summarize(text="Длинный тестовый текст для проверки.", max_tokens=300)

        assert result == "Краткое содержание тестового текста."

    @responses.activate
    def test_summarize_empty_response_raises(self):
        """Пустой ответ от API должен вызывать ValueError."""
        # Токен
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # Пустой ответ (без choices)
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/chat/completions",
            json={"choices": []},
            status=200,
        )

        client = GigaChatClient()

        with pytest.raises(ValueError, match="Пустой ответ от GigaChat API"):
            client.summarize(text="Тестовый текст", max_tokens=300)

    @responses.activate
    def test_summarize_client_error_no_retry(self):
        """Ошибка 4xx (клиентская) не должна вызывать повторные попытки."""
        # Токен
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # Ошибка 400 (невалидный запрос) — должна сразу выбросить исключение
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/chat/completions",
            json={"error": "Bad Request"},
            status=400,
        )

        client = GigaChatClient()

        with pytest.raises(Exception):
            client.summarize(text="Тестовый текст", max_tokens=300)

        # Проверяем, что был только ОДИН запрос к /chat/completions (без ретрая)
        chat_requests = [
            call for call in responses.calls
            if "/chat/completions" in call.request.url
        ]
        assert len(chat_requests) == 1

    @responses.activate
    def test_summarize_server_error_with_retry(self):
        """При ошибке 5xx клиент должен сделать повторную попытку."""
        # Токен
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # Первый запрос — ошибка 503, второй — успех
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/chat/completions",
            json={"error": "Service Unavailable"},
            status=503,
        )
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/chat/completions",
            json={
                "choices": [
                    {"message": {"content": "Успешный ответ после ретрая"}}
                ]
            },
            status=200,
        )

        client = GigaChatClient()
        result = client.summarize(text="Тестовый текст", max_tokens=300)

        assert result == "Успешный ответ после ретрая"

        # Проверяем, что было ДВА запроса к /chat/completions
        chat_requests = [
            call for call in responses.calls
            if "/chat/completions" in call.request.url
        ]
        assert len(chat_requests) == 2
