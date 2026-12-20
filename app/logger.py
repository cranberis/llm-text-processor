"""
Модуль логирования.

Использует стандартный logging с JSON-форматтером для структурированного вывода.
JSON-формат позволяет машиночитаемо парсить логи (grep по полям, отправка в ELK/Loki)
и является следующим шагом после текстового формата.

Уровень логирования настраивается через переменную окружения LOG_LEVEL.

Пример использования в других модулях:
    from app.logger import logger
    logger.info("Приложение запущено")
    logger.error("Произошла ошибка: %s", error_message)
"""

import json
import logging
import sys

from app.config import LOG_LEVEL


class JSONFormatter(logging.Formatter):
    """Форматтер, сериализующий каждую запись лога в JSON-объект.

    Поля: timestamp, level, logger, message. При наличии исключения
    добавляется поле exc_info со стеком.
    ensure_ascii=False — чтобы кириллица оставалась читаемой,
    а не экранировалась в \\uXXXX.
    """

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_entry["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def _setup_logger() -> logging.Logger:
    """Настраивает и возвращает логгер приложения.

    Функция приватная (нижнее подчёркивание): публичный API модуля —
    готовый объект logger, который импортируют другие модули.
    """
    app_logger = logging.getLogger("llm_text_processor")

    # Преобразуем строку уровня из env в константу logging:
    # "INFO" -> logging.INFO, "DEBUG" -> logging.DEBUG.
    # При некорректном значении по умолчанию используем INFO.
    app_logger.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))

    # Выводим в stdout, а не stderr: при перенаправлении вывода
    # (uvicorn > app.log) логи попадают в тот же поток, что и stdout сервера.
    # Проверяем handlers перед добавлением: при повторном импорте модуля
    # не хотим дублировать хэндлер и получать двойные строки в логах.
    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JSONFormatter())
        app_logger.addHandler(handler)

    return app_logger


logger = _setup_logger()
