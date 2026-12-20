"""
Тесты FastAPI-эндпоинта (app/main.py).

Используем TestClient из FastAPI для тестирования HTTP-запросов.
Мокаем вызовы к LLM через библиотеку responses, чтобы не зависеть от реального API.
"""

import responses
from fastapi.testclient import TestClient

from app.main import app
from app.config import GIGACHAT_API_URL, GIGACHAT_CHAT_URL
from app.services import cache, llm_client

# Создаём тестовый клиент
client = TestClient(app)

# Базовый URL для мокирования
MOCK_API_URL = GIGACHAT_API_URL
MOCK_CHAT_URL = GIGACHAT_CHAT_URL


class TestSummarizeEndpoint:
    """Тесты эндпоинта POST /summarize."""

    def setup_method(self):
        """
        Очищаем кеш и сбрасываем состояние токена перед каждым тестом.
        Это гарантирует изоляцию: каждый тест начинает с «чистого» клиента
        и реально обращается к моку oauth, а не переиспользует токен прошлого теста.
        """
        cache.clear()
        llm_client._token = None
        llm_client._token_expires_at = 0.0

    @responses.activate
    def test_summarize_success(self):
        """Успешный запрос должен возвращать 200 OK с результатом суммаризации."""
        # 1. Мокируем получение токена
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # 2. Мокируем запрос к модели
        responses.add(
            responses.POST,
            f"{MOCK_CHAT_URL}/chat/completions",
            json={
                "choices": [
                    {"message": {"content": "Краткое содержание тестового текста."}}
                ]
            },
            status=200,
        )

        # 3. Отправляем запрос
        response = client.post(
            "/summarize",
            json={
                "text": "Длинный тестовый текст для проверки суммаризации. " * 10,
                "max_tokens": 300,
            },
        )

        # 4. Проверяем ответ
        assert response.status_code == 200
        data = response.json()
        assert data["summary"] == "Краткое содержание тестового текста."
        assert data["model"] == "GigaChat"
        assert data["cached"] is False
        assert data["fallback"] is False
        assert "processing_time_ms" in data

    def test_summarize_validation_error_empty_text(self):
        """Пустой текст должен возвращать 422 Unprocessable Entity."""
        response = client.post("/summarize", json={"text": "", "max_tokens": 300})

        assert response.status_code == 422
        data = response.json()
        assert "detail" in data

    def test_summarize_validation_error_short_text(self):
        """Слишком короткий текст (меньше 50 символов) должен возвращать 422."""
        response = client.post(
            "/summarize", json={"text": "Короткий текст", "max_tokens": 300}
        )

        assert response.status_code == 422
        data = response.json()
        assert "detail" in data

    def test_summarize_validation_error_whitespace_only(self):
        """Текст из одних пробелов должен возвращать 422."""
        response = client.post(
            "/summarize", json={"text": "   " * 20, "max_tokens": 300}
        )

        assert response.status_code == 422
        data = response.json()
        assert "detail" in data

    @responses.activate
    def test_summarize_fallback_on_llm_error(self):
        """При сбое LLM должен возвращаться fallback-ответ с HTTP 200 и флагом fallback=True."""
        # 1. Мокируем получение токена
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # 2. Мокируем ошибку 503 от LLM (все попытки исчерпаны)
        for _ in range(3):  # 3 попытки (LLM_MAX_ATTEMPTS=3)
            responses.add(
                responses.POST,
                f"{MOCK_CHAT_URL}/chat/completions",
                json={"error": "Service Unavailable"},
                status=503,
            )

        # 3. Отправляем запрос
        response = client.post(
            "/summarize",
            json={
                "text": "Длинный тестовый текст для проверки суммаризации. " * 10,
                "max_tokens": 300,
            },
        )

        # 4. Проверяем fallback-ответ
        assert response.status_code == 200
        data = response.json()
        assert "⚠️ Сервис суммаризации временно недоступен" in data["summary"]
        assert data["cached"] is False
        assert data["fallback"] is True

    @responses.activate
    def test_summarize_cache_hit(self):
        """Повторный запрос с одинаковыми параметрами должен возвращать cached=True."""
        # 1. Мокируем получение токена
        responses.add(
            responses.POST,
            f"{MOCK_API_URL}/oauth",
            json={"access_token": "mock_token", "expires_at": 9999999999},
            status=200,
        )

        # 2. Мокируем запрос к модели (только один раз)
        responses.add(
            responses.POST,
            f"{MOCK_CHAT_URL}/chat/completions",
            json={
                "choices": [
                    {"message": {"content": "Краткое содержание тестового текста."}}
                ]
            },
            status=200,
        )

        # 3. Первый запрос (Cache MISS)
        response1 = client.post(
            "/summarize",
            json={
                "text": "Длинный тестовый текст для проверки суммаризации. " * 10,
                "max_tokens": 300,
            },
        )
        assert response1.status_code == 200
        data1 = response1.json()
        assert data1["cached"] is False

        # 4. Второй запрос с теми же параметрами (Cache HIT)
        response2 = client.post(
            "/summarize",
            json={
                "text": "Длинный тестовый текст для проверки суммаризации. " * 10,
                "max_tokens": 300,
            },
        )
        assert response2.status_code == 200
        data2 = response2.json()
        assert data2["cached"] is True
        assert data2["fallback"] is False
        assert data2["summary"] == "Краткое содержание тестового текста."
