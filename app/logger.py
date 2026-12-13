"""
Настройка логирования приложения.

Используем стандартный модуль logging с форматированием,
удобным для чтения в консоли и анализа в продакшне.

Формат логов: ВРЕМЯ | УРОВЕНЬ | ИМЯ_ЛОГГЕРА | СООБЩЕНИЕ

Пример:
    2026-12-13 18:45:23 | INFO     | llm_text_processor | Запрос к LLM отправлен
    2026-12-13 18:45:24 | ERROR    | llm_text_processor | Ошибка при вызове API: timeout

Уровень логирования настраивается через переменную окружения LOG_LEVEL.
"""

import logging
import sys

from app.config import LOG_LEVEL


def setup_logger(name: str = "llm_text_processor") -> logging.Logger:
    """
    Создаёт и настраивает логгер для приложения.

    Args:
        name: Имя логгера. Используется для фильтрации логов
              и отображения в формате "ВРЕМЯ | УРОВЕНЬ | ИМЯ | СООБЩЕНИЕ".

    Returns:
        Настроенный экземпляр логгера, готовый к использованию.

    Пример использования:
        from app.logger import logger
        logger.info("Приложение запущено")
        logger.error("Произошла ошибка: %s", error_message)
    """
    # Создаём логгер с указанным именем
    logger = logging.getLogger(name)

    # Преобразуем строку уровня логирования в константу logging.
    # Например, "INFO" -> logging.INFO, "DEBUG" -> logging.DEBUG.
    # Если передано некорректное значение, по умолчанию используем INFO.
    log_level = getattr(logging, LOG_LEVEL.upper(), logging.INFO)

    # Устанавливаем минимальный уровень логирования для логгера.
    # Сообщения с уровнем ниже этого будут игнорироваться.
    logger.setLevel(log_level)

    # Создаём handler для вывода логов в консоль (stdout).
    # Используем stdout вместо stderr, чтобы логи были видны
    # при обычном перенаправлении вывода.
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)

    # Формат вывода логов:
    # - %(asctime)s — время события (год-месяц-день часы:минуты:секунды)
    # - %(levelname)-8s — уровень логирования, выровненный по ширине 8 символов
    # - %(name)s — имя логгера (для понимания, какой модуль написал лог)
    # - %(message)s — само сообщение
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console_handler.setFormatter(formatter)

    # Добавляем handler к логгеру, если он ещё не добавлен.
    # Это важно: если setup_logger() вызовут несколько раз,
    # мы не хотим дублировать handler и получать повторяющиеся логи.
    if not logger.handlers:
        logger.addHandler(console_handler)

    return logger


# Глобальный логгер для всего приложения.
# Импортируем его в других модулях:
#   from app.logger import logger
#   logger.info("Сообщение")
logger = setup_logger()
