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


class TestCacheLogging:
    """Тесты логирования событий кеша через caplog.

    Проверяют, что ключевые события кеша (HIT/MISS) действительно записываются
    в лог на заявленных уровнях — это то, что заявлено в README, но не было
    покрыто тестами. Используется pytest-фикстура caplog, которая перехватывает
    записи стандартного логгера без реального вывода в консоль/файл.
    """

    def setup_method(self):
        """Создаём свежий экземпляр кеша перед каждым тестом."""
        self.cache = InMemoryCache()

    def test_cache_hit_is_logged_at_info_level(self, caplog):
        """Cache HIT должен логироваться на уровне INFO."""
        import logging

        key = InMemoryCache.generate_key("Тест логов HIT", 300)
        self.cache.set(key, "Значение")

        # Первый get — MISS (запись только что создана, но get проверяет TTL)
        # Второй get — HIT (запись уже в кеше)
        self.cache.get(key)  # priming
        with caplog.at_level(logging.INFO, logger="llm_text_processor"):
            self.cache.get(key)

        hit_messages = [
            rec.message
            for rec in caplog.records
            if rec.levelno >= logging.INFO and "HIT" in rec.message.upper()
        ]
        assert len(hit_messages) >= 1, "Ожидалось логирование Cache HIT на уровне INFO"

    def test_cache_miss_is_logged_at_debug_level(self, caplog):
        """Cache MISS должен логироваться на уровне DEBUG."""
        import logging

        key = InMemoryCache.generate_key("Тест логов MISS", 300)
        # Ключа нет в кеше — должен быть MISS
        with caplog.at_level(logging.DEBUG, logger="llm_text_processor"):
            self.cache.get(key)

        miss_messages = [
            rec.message
            for rec in caplog.records
            if rec.levelno >= logging.DEBUG and "MISS" in rec.message.upper()
        ]
        assert (
            len(miss_messages) >= 1
        ), "Ожидалось логирование Cache MISS на уровне DEBUG"


class TestCacheEvictionAndModelKey:
    """Тесты вытеснения по размеру и учёта модели в ключе кеша."""

    def setup_method(self):
        """Кеш с маленьким max_size для проверки вытеснения."""
        self.cache = InMemoryCache(ttl_seconds=600, max_size=2)

    def test_eviction_on_max_size(self):
        """При переполнении oldest-запись вытесняется по FIFO."""
        key1 = InMemoryCache.generate_key("Первый запрос", 300)
        key2 = InMemoryCache.generate_key("Второй запрос", 300)
        key3 = InMemoryCache.generate_key("Третий запрос", 300)

        self.cache.set(key1, "Значение 1")
        self.cache.set(key2, "Значение 2")

        # Третий set должен вытеснить key1 (oldest)
        self.cache.set(key3, "Значение 3")

        assert self.cache.get(key1) is None, "Oldest-запись должна быть вытеснена"
        assert self.cache.get(key2) == "Значение 2"
        assert self.cache.get(key3) == "Значение 3"

    def test_different_models_produce_different_keys(self):
        """Разные модели (или версии промпта) дают разные ключи кеша."""
        key_giga = InMemoryCache.generate_key("Текст", 300, model="GigaChat")
        key_pro = InMemoryCache.generate_key("Текст", 300, model="GigaChat-Pro")
        key_same = InMemoryCache.generate_key("Текст", 300, model="GigaChat")

        assert key_giga != key_pro, "Разные модели должны давать разные ключи"
        assert key_giga == key_same, "Одинаковые параметры — одинаковый ключ"
