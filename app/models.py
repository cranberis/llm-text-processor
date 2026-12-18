"""
Pydantic-модели для валидации входных и выходных данных API.

Использование Pydantic обеспечивает:
1. Автоматическую валидацию типов и ограничений (длина текста и т.д.).
2. Генерацию схемы OpenAPI (Swagger UI) "из коробки".
3. Защиту от некорректных данных на самом раннем этапе.
"""

from pydantic import BaseModel, Field, field_validator


class SummarizeRequest(BaseModel):
    """
    Модель запроса на суммаризацию текста.
    """

    text: str = Field(
        ...,
        min_length=50,
        max_length=10000,
        description="Исходный текст для суммаризации (от 50 до 10000 символов)",
    )
    max_tokens: int = Field(
        default=300,
        ge=50,
        le=1000,
        description="Максимальное количество токенов в ответе (по умолчанию 300)",
    )

    @field_validator("text")
    @classmethod
    def text_must_not_be_empty_or_whitespace(cls, v: str) -> str:
        """
        Дополнительная проверка: текст не должен состоять только из пробелов.
        Также автоматически удаляем лишние пробелы по краям.
        """
        if not v.strip():
            raise ValueError("Текст не может состоять только из пробелов")
        return v.strip()


class SummarizeResponse(BaseModel):
    """
    Модель успешного ответа от сервиса.

    Поле `fallback` позволяет клиенту программно отличить реальный ответ LLM
    от заглушки при недоступности провайдера — без парсинга текста summary.
    """

    summary: str = Field(..., description="Суммаризированный текст")
    model: str = Field(..., description="Использованная LLM-модель")
    cached: bool = Field(default=False, description="Был ли ответ взят из кеша")
    fallback: bool = Field(
        default=False,
        description=(
            "Признак того, что вернулась заглушка вместо реального ответа LLM. "
            "True — провайдер недоступен, использован fallback-ответ."
        ),
    )
    processing_time_ms: float = Field(
        ..., description="Время обработки запроса в миллисекундах"
    )
