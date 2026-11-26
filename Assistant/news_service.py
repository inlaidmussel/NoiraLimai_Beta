"""
news_service.py - Служба оперативных мировых новостей для ПК-Помощника.
Источники:
1. Официальный новостной RSS-поток: https://iz.ru/xml/rss/mir.xml
2. Рубрика «В мире» сайта Известия: https://iz.ru/rubric/mir
"""

import time
import re
import html
import logging
from typing import List, Dict, Any, Optional
import requests

logger = logging.getLogger("NewsService")

NEWS_ALIASES = {
    "бинанс": "binance",
    "бинансе": "binance",
    "бинанса": "binance",
    "бинансом": "binance",
    "binance": "бинанс",
    "крипта": "криптовалют",
    "крипты": "криптовалют",
    "крипте": "криптовалют",
    "криптовалюта": "криптовалют",
    "биткоин": "bitcoin",
    "биток": "bitcoin",
    "эфир": "ethereum",
    "эфириум": "ethereum",
    "гугл": "google",
    "эппл": "apple",
    "тесла": "tesla",
    "майкрософт": "microsoft",
    "трамп": "трамп",
    "зеленский": "зеленск",
    "путин": "путин",
    "байден": "байден",
    "китай": "кита",
    "сша": "сша",
    "ес": "евросоюз"
}


def clean_news_brief(title: str, desc: str) -> str:
    """
    Формирует краткую суть самой новости (1-2 предложения) вместо сухого заголовка или ссылки.
    Очищает журналистские штампы, ссылки на материалы и временные метки.
    """
    raw = desc.strip() if desc else title.strip()

    # Удаление дат вида '2 ноября 2026, 04:29'
    raw = re.sub(
        r'\s*\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+\d{4},\s+\d{2}:\d{2}',
        '', raw
    )

    # Удаление приписок источников и редакционных клише
    raw = re.sub(r'\s*[-—]\s*(?:в материале|сообщают|сообщает)\s*«?Извести[йя]»?\.?', '', raw)
    raw = re.sub(r'\s*Что\s+(?:сейчас\s+)?происходит.*', '', raw)
    raw = re.sub(r'\s*Как\s+могут\s+измениться.*', '', raw)
    raw = re.sub(r'\s*Кого\s+затронут.*', '', raw)
    raw = re.sub(
        r'\s*Об\s+этом\s+.*?(?:сообщает|сообщил|заявил|рассказал|проинформировал|стало известно|сообщается).*?\.',
        '', raw, flags=re.IGNORECASE
    )

    # Разбивка на предложения и выбор главных 1-2 предложений (до 200 символов)
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', raw) if s.strip()]
    if sentences:
        res = sentences[0]
        if len(sentences) > 1 and len(res) < 110 and (len(res) + len(sentences[1]) <= 220):
            res += " " + sentences[1]
        raw = res

    if not raw or len(raw) < 15:
        raw = title.strip()
        raw = re.sub(r'\s*\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+\d{4},\s+\d{2}:\d{2}', '', raw)

    raw = raw.strip()
    if raw and not raw.endswith(('.', '!', '?')):
        raw += '.'

    return raw


class NewsService:
    """Сервис получения и фильтрации свежих мировых новостей."""

    CACHE_TTL_SECONDS = 180  # 3 минуты кэширования

    def __init__(self):
        self._cached_articles: List[Dict[str, Any]] = []
        self._last_fetch_time: float = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8'
        })

    def _fetch_all(self) -> List[Dict[str, Any]]:
        now = time.time()
        if self._cached_articles and (now - self._last_fetch_time < self.CACHE_TTL_SECONDS):
            return self._cached_articles

        articles = []
        seen_urls = set()

        # 1. Загрузка из официального RSS-потока рубрики «В мире» (содержит полные описания новостей)
        try:
            resp = self.session.get('https://iz.ru/xml/rss/mir.xml', timeout=5)
            if resp.status_code == 200:
                xml = resp.text
                items = re.findall(r'<item>(.*?)</item>', xml, re.DOTALL)
                for it in items:
                    title_m = re.search(r'<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>', it, re.DOTALL)
                    link_m = re.search(r'<link>(.*?)</link>', it, re.DOTALL)
                    desc_m = re.search(r'<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>', it, re.DOTALL)

                    t_str = html.unescape(title_m.group(1).strip()) if title_m else ''
                    l_str = link_m.group(1).strip() if link_m else ''
                    d_str = html.unescape(re.sub(r'<[^>]+>', '', desc_m.group(1)).strip()) if desc_m else ''

                    if t_str and l_str and l_str not in seen_urls:
                        seen_urls.add(l_str)
                        articles.append({
                            'title': t_str,
                            'url': l_str,
                            'desc': d_str,
                            'brief': clean_news_brief(t_str, d_str),
                            'source': 'iz.ru'
                        })
        except Exception as e:
            logger.warning(f"Ошибка чтения RSS новостей: {e}")

        # 2. Дополнительная загрузка из главной HTML-рубрики только как дополнение
        if len(articles) < 5:
            try:
                resp = self.session.get('https://iz.ru/rubric/mir', timeout=4)
                if resp.status_code == 200:
                    content = resp.text
                    matches = re.findall(r'href="(/([0-9]{7})/[^"]+)"[^>]*>(.*?)</a>', content, re.DOTALL)
                    for href, num, inner in matches:
                        title = html.unescape(re.sub(r'<[^>]+>', ' ', inner).strip())
                        title = re.sub(r'\s+', ' ', title)
                        title = re.sub(r'^(Мир|Экономика|Политика)\s+', '', title).strip()
                        full_url = f'https://iz.ru{href}'
                        if len(title) > 20 and full_url not in seen_urls and not any(s in title.lower() for s in ['фото', 'видео', 'подробнее', 'все новости']):
                            seen_urls.add(full_url)
                            articles.append({
                                'title': title,
                                'url': full_url,
                                'desc': '',
                                'brief': clean_news_brief(title, ''),
                                'source': 'iz.ru'
                            })
            except Exception as e:
                logger.warning(f"Ошибка чтения HTML новостей: {e}")

        if articles:
            self._cached_articles = articles
            self._last_fetch_time = now
            return articles

        return self._cached_articles

    def get_news(self, topic_or_query: Optional[str] = None, max_count: int = 5) -> List[Dict[str, Any]]:
        """Возвращает список свежих новостей, опционально отфильтрованных по теме."""
        all_news = self._fetch_all()
        if not all_news:
            return []

        if not topic_or_query:
            return all_news[:max_count]

        # Очистка стоп-слов из запроса
        stop_words = {
            'новости', 'новость', 'новостях', 'новостей', 'сводка', 'покажи', 'расскажи',
            'дай', 'какие', 'что', 'там', 'про', 'о', 'об', 'в', 'мире', 'свежие', 'последние', 'сегодня'
        }
        terms = [t.lower() for t in re.findall(r'[a-zA-Zа-яА-Я0-9]{3,}', topic_or_query) if t.lower() not in stop_words]

        if not terms:
            return all_news[:max_count]

        expanded_terms = set(terms)
        for t in list(terms):
            if t in NEWS_ALIASES:
                expanded_terms.add(NEWS_ALIASES[t])
            if len(t) >= 5:
                expanded_terms.add(t[:5])

        matched = []
        for item in all_news:
            searchable = (item['title'] + ' ' + item.get('desc', '') + ' ' + item.get('brief', '')).lower()
            score = sum(1 for term in expanded_terms if term in searchable)
            if score > 0:
                matched.append((score, item))

        if matched:
            matched.sort(key=lambda x: x[0], reverse=True)
            return [m[1] for m in matched][:max_count]

        # Если прямого совпадения по теме нет, возвращаем главные свежие мировые новости
        return all_news[:max_count]

    def format_news_card(self, news_items: List[Dict[str, Any]], topic: Optional[str] = None) -> str:
        """
        Форматирует новости строго по ТЗ пользователя:
        - Без скобок со ссылкой на источник (без (https://...) и без (iz.ru/rubric/mir)).
        - Сама новость очень кратко (1-2 предложения сути события), а не просто заголовок.
        """
        if not news_items:
            return (
                "📰 **Актуальные мировые новости:**\n\n"
                "В настоящий момент не удалось загрузить свежие новости. "
                "Пожалуйста, проверьте подключение к сети или повторите запрос позже."
            )

        header = "📰 **Актуальные мировые новости:**"
        if topic:
            header = f"📰 **Новости по запросу «{topic}»:**"

        lines = [header, ""]
        for i, item in enumerate(news_items, 1):
            brief_text = item.get('brief') or clean_news_brief(item.get('title', ''), item.get('desc', ''))
            lines.append(f"{i}. {brief_text}\n")

        lines.append("⚡ Источник: «Известия»")
        return "\n".join(lines)

    def get_summary_for_ai(self, query: str, limit: int = 6) -> str:
        """Подготавливает краткую сводку новостей для передачи контекста в Gemini AI."""
        all_news = self._fetch_all()
        if not all_news:
            return ""

        matched = self.get_news(query, max_count=3)
        combined = []
        seen_urls = set()
        for m in matched:
            if m['url'] not in seen_urls:
                seen_urls.add(m['url'])
                combined.append(m)

        for it in all_news:
            if it['url'] not in seen_urls and len(combined) < limit:
                seen_urls.add(it['url'])
                combined.append(it)

        summary_lines = []
        for it in combined:
            b = it.get('brief') or clean_news_brief(it.get('title', ''), it.get('desc', ''))
            summary_lines.append(f"- {b}")
        return "\n".join(summary_lines)
