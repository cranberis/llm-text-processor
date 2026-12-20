"""
Бизнес-логика сервиса суммаризации.

Связывает воедино кеш, LLM-клиент и пост-обработку данных.
Реализует полный пайплайн обработки запроса в соответствии с принципами production-like.
"""

import time

from app.cache import InMemoryCache
from app.llm_client import GigaChatClient
from app.logger import logger
from app.models import SummarizeRequest, SummarizeResponse

# Версия системного промпта. При изменении промпта в llm_client.py
# инкрементируйте эту константу — старые записи кеша автоматически
# станут невалидными благодаря участию prompt_version в ключе кеша.
PROMPT_VERSION = "v1"

# Инициализируем синглтоны зависимостей на уровне модуля.
# Это эффективнее, чем создавать их при каждом запросе.
llm_client = GigaChatClient()
cache = InMemoryCache()


def process_summarization(request: SummarizeRequest) -> SummarizeResponse:
    """
    Основной пайплайн суммаризации текста.

    Алгоритм:
    1. Генерирует детерминированный ключ кеша.
    2. Проверяет наличие готового ответа в кеше.
    3. Если есть (Cache HIT) -> возвращает из кеша.
    4. Если нет (Cache MISS) -> вызывает LLM -> сохраняет в кеш.
    5. При сбое LLM -> возвращает безопасный fallback-ответ с явным флагом.
    6. Формирует и возвращает строгий Pydantic-ответ с метриками времени.
    """
    start_time = time.perf_counter()
    logger.info(
        "Начало обработки запроса на суммаризацию (длина текста: %d)", len(request.text)
    )

    # 1. Генерация ключа кеша
    cache_key = InMemoryCache.generate_key(
        request.text,
        request.max_tokens,
        model=llm_client.model,
        prompt_version=PROMPT_VERSION,
    )

    # 2. Проверка кеша
    cached_summary = cache.get(cache_key)

    if cached_summary is not None:
        # Сценарий Cache HIT
        processing_time_ms = (time.perf_counter() - start_time) * 1000
        logger.info("Запрос успешно обслужен из кеша за %.2f мс", processing_time_ms)
        return SummarizeResponse(
            summary=cached_summary,
            model=llm_client.model,
            cached=True,
            fallback=False,
            processing_time_ms=round(processing_time_ms, 2),
        )

    # 3. Сценарий Cache MISS: вызов LLM
    logger.info("Cache MISS. Отправка запроса к внешней LLM...")
    try:
        summary = llm_client.summarize(text=request.text, max_tokens=request.max_tokens)
    except (RuntimeError, ValueError) as e:
        # Graceful degradation: fallback только при осмысленных ошибках интеграции.
        # RuntimeError — сетевые сбои, исчерпание retry.
        # ValueError — некорректный ответ модели (пустой content, нет choices).
        # Более широкие исключения (KeyError, TypeError и т.п.) не маскируются —
        # они пройдут дальше как 500, что правильно для диагностики багов.
        logger.error("Сбой интеграции с LLM, активация fallback: %s", e)
        fallback_text = "⚠️ Сервис суммаризации временно недоступен из-за проблем с внешним провайдером. Пожалуйста, попробуйте позже."
        processing_time_ms = (time.perf_counter() - start_time) * 1000
        return SummarizeResponse(
            summary=fallback_text,
            model=llm_client.model,
            cached=False,
            fallback=True,
            processing_time_ms=round(processing_time_ms, 2),
        )

    # 4. Пост-обработка (дополнительная очистка)
    clean_summary = summary.strip()

    # 5. Сохранение результата в кеш для будущих запросов
    cache.set(cache_key, clean_summary)

    # 6. Формирование финального ответа
    processing_time_ms = (time.perf_counter() - start_time) * 1000
    logger.info("Суммаризация успешно завершена за %.2f мс", processing_time_ms)

    return SummarizeResponse(
        summary=clean_summary,
        model=llm_client.model,
        cached=False,
        fallback=False,
        processing_time_ms=round(processing_time_ms, 2),
    )
