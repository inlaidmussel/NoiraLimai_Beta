"""
weather_service.py - Служба оперативного прогноза и текущей погоды для ПК-Помощника.
Поддерживает 14 ключевых городов мира, одиночные запросы по городам и геопоиск Open-Meteo.
"""

import time
import logging
from dataclasses import dataclass
from typing import List, Dict, Any, Optional, Tuple

import requests

logger = logging.getLogger("WeatherService")

# Таблица соответствия WMO Weather Interpretation Codes (WW)
# Включает учет дневного / ночного времени для солнца/ясно
WMO_WEATHER_CONDITIONS: Dict[int, Dict[str, Any]] = {
    0: {
        "day": ("ясно, солнечно", "☀️"),
        "night": ("ясно", "🌙")
    },
    1: {
        "day": ("преимущественно ясно", "🌤️"),
        "night": ("преимущественно ясно", "🌤️")
    },
    2: {
        "day": ("переменная облачность", "⛅"),
        "night": ("переменная облачность", "⛅")
    },
    3: {
        "day": ("пасмурно", "☁️"),
        "night": ("пасмурно", "☁️")
    },
    45: {
        "day": ("туман", "🌫️"),
        "night": ("туман", "🌫️")
    },
    48: {
        "day": ("изморозь, туман", "🌫️"),
        "night": ("изморозь, туман", "🌫️")
    },
    51: {
        "day": ("легкая морось", "🌦️"),
        "night": ("легкая морось", "🌦️")
    },
    53: {
        "day": ("умеренная морось", "🌧️"),
        "night": ("умеренная морось", "🌧️")
    },
    55: {
        "day": ("плотная морось", "🌧️"),
        "night": ("плотная морось", "🌧️")
    },
    56: {
        "day": ("ледяная морось", "🌧️"),
        "night": ("ледяная морось", "🌧️")
    },
    57: {
        "day": ("сильная ледяная морось", "🌧️"),
        "night": ("сильная ледяная морось", "🌧️")
    },
    61: {
        "day": ("небольшой дождь", "🌦️"),
        "night": ("небольшой дождь", "🌦️")
    },
    63: {
        "day": ("дождь", "🌧️"),
        "night": ("дождь", "🌧️")
    },
    65: {
        "day": ("сильный дождь", "🌧️"),
        "night": ("сильный дождь", "🌧️")
    },
    66: {
        "day": ("ледяной дождь", "🌧️"),
        "night": ("ледяной дождь", "🌧️")
    },
    67: {
        "day": ("сильный ледяной дождь", "🌧️"),
        "night": ("сильный ледяной дождь", "🌧️")
    },
    71: {
        "day": ("небольшой снег", "🌨️"),
        "night": ("небольшой снег", "🌨️")
    },
    73: {
        "day": ("снег", "🌨️"),
        "night": ("снег", "🌨️")
    },
    75: {
        "day": ("сильный снегопад", "❄️"),
        "night": ("сильный снегопад", "❄️")
    },
    77: {
        "day": ("снежная крупа", "❄️"),
        "night": ("снежная крупа", "❄️")
    },
    80: {
        "day": ("кратковременный дождь", "🌦️"),
        "night": ("кратковременный дождь", "🌦️")
    },
    81: {
        "day": ("умеренный ливень", "🌧️"),
        "night": ("умеренный ливень", "🌧️")
    },
    82: {
        "day": ("шквальный ливень", "⛈️"),
        "night": ("шквальный ливень", "⛈️")
    },
    85: {
        "day": ("небольшой снегопад", "🌨️"),
        "night": ("небольшой снегопад", "🌨️")
    },
    86: {
        "day": ("сильный снегопад", "❄️"),
        "night": ("сильный снегопад", "❄️")
    },
    95: {
        "day": ("гроза", "⚡"),
        "night": ("гроза", "⚡")
    },
    96: {
        "day": ("гроза с мелким градом", "⛈️"),
        "night": ("гроза с мелким градом", "⛈️")
    },
    99: {
        "day": ("гроза с сильным градом", "⛈️"),
        "night": ("гроза с сильным градом", "⛈️")
    },
}

def format_wind_label(wind_ms: float) -> str:
    """Возвращает человекочитаемое описание скорости ветра на русском."""
    try:
        speed = max(0.0, float(wind_ms))
    except (TypeError, ValueError):
        speed = 0.0
    if speed < 1.5:
        return "безветренно"
    if speed < 5.0:
        return "слабый ветер"
    if speed < 9.0:
        return "ветрено"
    if speed < 14.0:
        return "сильный ветер"
    return "штормовой ветер"


@dataclass
class CityWeatherDTO:
    ru_name: str
    en_name: str
    temp_c: int
    condition: str
    emoji: str
    is_day: bool
    formatted_temp: str
    wind_speed_ms: float = 0.0

    @property
    def wind_label(self) -> str:
        return format_wind_label(self.wind_speed_ms)

    def to_card_line(self) -> str:
        """Возвращает строку формата: • Город (City): <температура>°C, <состояние>, <ветер>"""
        wind_part = f", {self.wind_label} ({round(self.wind_speed_ms)} м/с)"
        return f"• **{self.ru_name} ({self.en_name}):** {self.formatted_temp}, {self.condition}{wind_part}"


class WeatherService:
    """Сервис получения оперативной погоды через бесплатный высокоскоростной API Open-Meteo."""

    CACHE_TTL_SECONDS = 240  # 4 минуты кэширования

    # 14 ключевых городов по ТЗ пользователя
    DEFAULT_CITIES: List[Dict[str, Any]] = [
        {"ru": "Москва", "en": "Moscow", "lat": 55.7558, "lon": 37.6173, "aliases": ["москв", "moscow", "мск"]},
        {"ru": "Санкт-Петербург", "en": "Saints-Petersburg", "lat": 59.9343, "lon": 30.3351, "aliases": ["петербург", "санкт-петербург", "питер", "спб", "saint petersburg", "saints-petersburg", "spb"]},
        {"ru": "Владивосток", "en": "Vladivostok", "lat": 43.1155, "lon": 131.8855, "aliases": ["владивосток", "vladivostok", "влв"]},
        {"ru": "Новосибирск", "en": "Novosibirsk", "lat": 55.0084, "lon": 82.9357, "aliases": ["новосибирск", "novosibirsk", "новосиб", "нск"]},
        {"ru": "Пенза", "en": "Penza", "lat": 53.1959, "lon": 45.0183, "aliases": ["пенз", "penza"]},
        {"ru": "Берлин", "en": "Berlin", "lat": 52.5200, "lon": 13.4050, "aliases": ["берлин", "berlin"]},
        {"ru": "Варшава", "en": "Warsaw", "lat": 52.2297, "lon": 21.0122, "aliases": ["варшав", "warsaw"]},
        {"ru": "Париж", "en": "Paris", "lat": 48.8566, "lon": 2.3522, "aliases": ["париж", "paris"]},
        {"ru": "Лондон", "en": "London", "lat": 51.5074, "lon": -0.1278, "aliases": ["лондон", "london"]},
        {"ru": "Рим", "en": "Rome", "lat": 41.9028, "lon": 12.4964, "aliases": ["рим", "rome", "roma"]},
        {"ru": "Токио", "en": "Tokyo", "lat": 35.6762, "lon": 139.6503, "aliases": ["токио", "tokyo"]},
        {"ru": "Пекин", "en": "Pekin", "lat": 39.9042, "lon": 116.4074, "aliases": ["пекин", "pekin", "beijing"]},
        {"ru": "Нью-Йорк", "en": "New-York", "lat": 40.7128, "lon": -74.0060, "aliases": ["нью-йорк", "new-york", "new york", "nyc"]},
        {"ru": "Вашингтон", "en": "Washington  DC", "lat": 38.9072, "lon": -77.0369, "aliases": ["вашингтон", "washington", "washington dc", "dc"]}
    ]

    def __init__(self):
        self._cached_default_weather: List[CityWeatherDTO] = []
        self._last_default_fetch: float = 0.0
        self._single_city_cache: Dict[str, Tuple[CityWeatherDTO, float]] = {}
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AI_PC_Assistant/1.5"
        })

    def _parse_weather_condition(self, code: int, is_day: bool) -> Tuple[str, str]:
        """Преобразует WMO код погоды в понятное текстовое описание на русском и эмодзи."""
        entry = WMO_WEATHER_CONDITIONS.get(code)
        if not entry:
            return ("облачно", "☁️") if is_day else ("ясно", "🌙")
        mode = "day" if is_day else "night"
        return entry.get(mode, entry.get("day", ("ясно", "☀️")))

    def get_default_cities_weather(self, force_refresh: bool = False) -> List[CityWeatherDTO]:
        """
        Возвращает данные погоды для всех 14 целевых городов.
        Выполняет один пакетный HTTP-запрос к Open-Meteo.
        """
        now = time.time()
        if not force_refresh and self._cached_default_weather and (now - self._last_default_fetch < self.CACHE_TTL_SECONDS):
            return self._cached_default_weather

        lats = ",".join(str(c["lat"]) for c in self.DEFAULT_CITIES)
        lons = ",".join(str(c["lon"]) for c in self.DEFAULT_CITIES)
        url = f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lons}&current=temperature_2m,weather_code,is_day,wind_speed_10m&wind_speed_unit=ms"

        try:
            resp = self.session.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and len(data) == len(self.DEFAULT_CITIES):
                    results: List[CityWeatherDTO] = []
                    for i, c_meta in enumerate(self.DEFAULT_CITIES):
                        curr = data[i].get("current", {})
                        temp = round(curr.get("temperature_2m", 0))
                        is_day = bool(curr.get("is_day", 1))
                        w_code = int(curr.get("weather_code", 0))
                        wind_ms = float(curr.get("wind_speed_10m", 0.0) or 0.0)
                        cond_text, emoji = self._parse_weather_condition(w_code, is_day)

                        sign_temp = f"+{temp}°C" if temp > 0 else f"{temp}°C"
                        results.append(CityWeatherDTO(
                            ru_name=c_meta["ru"],
                            en_name=c_meta["en"],
                            temp_c=temp,
                            condition=cond_text,
                            emoji=emoji,
                            is_day=is_day,
                            formatted_temp=sign_temp,
                            wind_speed_ms=round(wind_ms, 1),
                        ))

                    self._cached_default_weather = results
                    self._last_default_fetch = now
                    return results
        except Exception as e:
            logger.warning(f"Ошибка при запросе погоды Open-Meteo: {e}")

        # Если сеть недоступна, но есть старый кэш — возвращаем его
        if self._cached_default_weather:
            return self._cached_default_weather

        # Резервный статический список на случай полного отсутствия сети
        fallback_results: List[CityWeatherDTO] = []
        for c in self.DEFAULT_CITIES:
            fallback_results.append(CityWeatherDTO(
                ru_name=c["ru"],
                en_name=c["en"],
                temp_c=10,
                condition="облачно",
                emoji="☁️",
                is_day=True,
                formatted_temp="+10°C",
                wind_speed_ms=2.0,
            ))
        return fallback_results

    def find_city_in_query(self, query: str) -> Optional[Dict[str, Any]]:
        """Ищет один из 14 городов в запросе пользователя по псевдонимам."""
        q_lower = query.lower()
        for c in self.DEFAULT_CITIES:
            for alias in c["aliases"]:
                if alias in q_lower:
                    return c
        return None

    def get_single_city_weather(self, city_name_or_query: str) -> Optional[CityWeatherDTO]:
        """Получает погоду для одного города (из встроенных 14 или через геопоиск)."""
        # 1. Проверяем среди 14 городов
        matched_meta = self.find_city_in_query(city_name_or_query)
        if matched_meta:
            all_cities = self.get_default_cities_weather()
            for dto in all_cities:
                if dto.ru_name == matched_meta["ru"] or dto.en_name == matched_meta["en"]:
                    return dto

        # 2. Проверяем кэш разовых городов
        clean_key = city_name_or_query.strip().lower()
        now = time.time()
        if clean_key in self._single_city_cache:
            dto, f_time = self._single_city_cache[clean_key]
            if now - f_time < self.CACHE_TTL_SECONDS:
                return dto

        # 3. Геопоиск через Open-Meteo Geocoding API
        try:
            geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={city_name_or_query.strip()}&count=1&language=ru"
            geo_resp = self.session.get(geo_url, timeout=4)
            if geo_resp.status_code == 200:
                geo_data = geo_resp.json()
                results = geo_data.get("results", [])
                if results:
                    top_match = results[0]
                    lat = top_match.get("latitude")
                    lon = top_match.get("longitude")
                    ru_n = top_match.get("name", city_name_or_query.title())
                    country = top_match.get("country", "")

                    w_url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,weather_code,is_day,wind_speed_10m&wind_speed_unit=ms"
                    w_resp = self.session.get(w_url, timeout=4)
                    if w_resp.status_code == 200:
                        w_data = w_resp.json().get("current", {})
                        temp = round(w_data.get("temperature_2m", 0))
                        is_day = bool(w_data.get("is_day", 1))
                        w_code = int(w_data.get("weather_code", 0))
                        wind_ms = float(w_data.get("wind_speed_10m", 0.0) or 0.0)
                        cond_text, emoji = self._parse_weather_condition(w_code, is_day)
                        sign_temp = f"+{temp}°C" if temp > 0 else f"{temp}°C"

                        en_label = country if country else city_name_or_query.title()
                        dto = CityWeatherDTO(
                            ru_name=ru_n,
                            en_name=en_label,
                            temp_c=temp,
                            condition=cond_text,
                            emoji=emoji,
                            is_day=is_day,
                            formatted_temp=sign_temp,
                            wind_speed_ms=round(wind_ms, 1),
                        )
                        self._single_city_cache[clean_key] = (dto, now)
                        return dto
        except Exception as e:
            logger.warning(f"Ошибка геопоиска города {city_name_or_query}: {e}")

        return None

    def format_weather_card(self, query: Optional[str] = None) -> str:
        """
        Форматирует сводку погоды в Markdown строго по ТЗ пользователя:
        температура и состояние погоды (облачно, солнечно и тд).
        """
        # Если в запросе упомянут конкретный город, возвращаем его
        if query:
            # Проверяем, не просит ли пользователь именно список городов
            is_all_cities_request = any(w in query.lower() for w in [
                "городов", "города", "в городах", "список городов", "все города", "мир", "по всем городам"
            ]) and not self.find_city_in_query(query)

            if not is_all_cities_request:
                matched_city = self.find_city_in_query(query)
                if matched_city:
                    single_dto = self.get_single_city_weather(query)
                    if single_dto:
                        return (
                            f"🌤️ **Сводка погоды — {single_dto.ru_name} ({single_dto.en_name}):**\n\n"
                            f"{single_dto.to_card_line()}\n\n"
                            f"💡 *Для просмотра погоды по всем городам напишите: «погода» или «погода городов».*"
                        )
                else:
                    # Если конкретный город в запросе не назван, берем город пользователя из config.json
                    try:
                        from config_manager import global_config_mgr
                        cfg_city = global_config_mgr.get_city()
                        if cfg_city:
                            single_dto = self.get_single_city_weather(cfg_city)
                            if single_dto:
                                return (
                                    f"🌤️ **Сводка погоды в вашем городе — {single_dto.ru_name} ({single_dto.en_name}):**\n\n"
                                    f"{single_dto.to_card_line()}\n\n"
                                    f"📍 *Город настроен в параметрах: {cfg_city}. Для просмотра других городов напишите: «погода городов».*"
                                )
                    except Exception:
                        pass

        # По умолчанию возвращаем все 14 городов
        cities = self.get_default_cities_weather()
        lines = ["🌤️ **СВОДКА ПОГОДЫ В ГОРОДАХ:**\n"]
        for c in cities:
            lines.append(c.to_card_line())

        return "\n".join(lines)

    def get_weather_for_query(self, query: Optional[str] = None) -> Optional[CityWeatherDTO]:
        """Возвращает DTO погоды для города из запроса или настроенного города пользователя."""
        if query and self.find_city_in_query(query):
            dto = self.get_single_city_weather(query)
            if dto:
                return dto
        try:
            from config_manager import global_config_mgr

            cfg_city = (global_config_mgr.get_city() or "").strip()
            if cfg_city:
                dto = self.get_single_city_weather(cfg_city)
                if dto:
                    return dto
        except Exception:
            pass
        cities = self.get_default_cities_weather()
        return cities[0] if cities else None

    def get_summary_for_ai(self) -> str:
        """Подготавливает краткую сводку для системного контекста Gemini AI."""
        cities = self.get_default_cities_weather()
        return "\n".join(f"- {c.ru_name} ({c.en_name}): {c.formatted_temp}, {c.condition}, {c.wind_label}" for c in cities)
