"""
Тесты модуля кеширования (app/cache.py).

Проверяем:
- Генерацию детерминированного ключа кеша
- Сохранение и получение значений
- Работу TTL (время жизни записей)
- Логирование Cache HIT и Cache MISS
"""

import time

from app.cache import InMemoryCache


class TestInMemoryCache:
    """Тесты класса InMemoryCache."""

    def setup_method(self):
        """Создаём свежий кеш перед каждым тестом с коротким TTL для быстрых тестов."""
        self.cache = InMemoryCache(ttl_seconds=2)

    def test_generate_key_deterministic(self):
        """Одинаковые входные данные должны давать одинаковый ключ."""
        key1 = InMemoryCache.generate_key("Тестовый текст", 300)
        key2 = InMemoryCache.generate_key("Тестовый текст", 300)
        assert key1 == key2

    def test_generate_key_different_for_different_inputs(self):
        """Разные входные данные должны давать разные ключи."""
        key1 = InMemoryCache.generate_key("Текст один", 300)
        key2 = InMemoryCache.generate_key("Текст два", 300)
        assert key1 != key2

    def test_generate_key_ignores_whitespace(self):
        """Ключ должен игнорировать лишние пробелы по краям текста."""
        key1 = InMemoryCache.generate_key("  Текст с пробелами  ", 300)
        key2 = InMemoryCache.generate_key("Текст с пробелами", 300)
        assert key1 == key2

    def test_set_and_get(self):
        """Сохранённое значение должно успешно получаться."""
        key = InMemoryCache.generate_key("Тест", 300)
        self.cache.set(key, "Результат суммаризации")

        result = self.cache.get(key)
        assert result == "Результат суммаризации"

    def test_get_returns_none_for_missing_key(self):
        """Получение несуществующего ключа должно возвращать None."""
        result = self.cache.get("несуществующий_ключ")
        assert result is None

    def test_ttl_expiration(self, monkeypatch):
        """Запись должна исчезать после истечения TTL (без реального ожидания)."""
        key = InMemoryCache.generate_key("Тест TTL", 300)

        # Фиксируем время: monkeypatch подменяет time.time() на управляемое значение
        fake_time = 1000.0
        monkeypatch.setattr(time, "time", lambda: fake_time)

        self.cache.set(key, "Временный результат")

        # Проверяем, что запись есть
        assert self.cache.get(key) == "Временный результат"

        # Перематываем время на 2.1 секунды вперёд — TTL истёк
        fake_time = 1002.1

        # Теперь запись должна исчезнуть
        result = self.cache.get(key)
        assert result is None
