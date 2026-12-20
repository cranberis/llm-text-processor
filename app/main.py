"""
Точка входа FastAPI-приложения.

Определяет HTTP-эндпоинты, подключает документацию и валидирует настройки при старте.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status

from app.config import validate_settings
from app.logger import logger
from app.models import SummarizeRequest, SummarizeResponse
from app.services import process_summarization


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Валидируем критические настройки при старте приложения.

    Если GIGACHAT_AUTH_KEY отсутствует, приложение не запустится.
    Валидация вынесена в жизненный цикл (lifespan), а не выполняется при
    импорте модуля: это позволяет импортировать приложение в тестах без
    заполненного .env — тесты используют моки и не требуют реальных секретов.
    """
    validate_settings()
    logger.info("Настройки валидированы, сервис готов к работе")
    yield


# Инициализация приложения с метаданными для Swagger UI (/docs)
app = FastAPI(
    title="LLM Text Summarizer",
    description="Сервис для суммаризации текста с использованием GigaChat API. "
    "Реализует кеширование, обработку ошибок и паттерны устойчивости.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.post(
    "/summarize",
    response_model=SummarizeResponse,
    status_code=status.HTTP_200_OK,
    tags=["Summarization"],
    summary="Суммаризация текста",
    description="Принимает текст и возвращает его краткое содержание. "
    "Автоматически использует кеш для повторяющихся запросов.",
    responses={
        200: {
            "description": "Успешная суммаризация (результат из кеша или от LLM)",
            "content": {
                "application/json": {
                    "example": {
                        "summary": "Краткое содержание текста...",
                        "model": "GigaChat",
                        "cached": False,
                        "processing_time_ms": 1250.5,
                    }
                }
            },
        },
        422: {
            "description": "Ошибка валидации входных данных (например, текст слишком короткий)"
        },
        500: {"description": "Внутренняя ошибка сервера"},
    },
)
def summarize_text(request: SummarizeRequest) -> SummarizeResponse:
    """
    Обработчик POST-запроса на суммаризацию.
    """
    logger.info("Получен новый запрос на эндпоинт /summarize")

    try:
        # Делегируем всю сложную логику в слой сервисов
        result = process_summarization(request)
        return result

    except Exception as e:
        # Ловим любые непредвиденные ошибки, логируем их и возвращаем клиенту
        # безопасный 500-й статус, не раскрывая внутренние детали реализации.
        logger.error(
            "Непредвиденная ошибка в эндпоинте /summarize: %s", e, exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Внутренняя ошибка сервера при обработке запроса",
        )
