"""
Rates Service for AI PC Assistant.
Fetches real-time exchange rates for USD/RUB, EUR/RUB from Central Bank of Russia (CBR),
and Bitcoin (BTC) price in USD and RUB from high-availability cryptocurrency sources
(Blockchain.info, Coinbase, Gate.io) with multi-tier fallback and local caching.
"""

import time
import json
import urllib.request
from typing import Dict, Any, Optional


class RatesService:
    def __init__(self, cache_ttl_sec: int = 45):
        self.cache_ttl = cache_ttl_sec
        self._cache: Dict[str, Any] = {}
        self._last_fetch_time: float = 0

    def get_rates(self) -> Dict[str, Any]:
        """Returns USD, EUR, and BTC rates with caching."""
        now = time.time()
        if self._cache and (now - self._last_fetch_time < self.cache_ttl):
            return self._cache

        data = {
            "usd_rub": None,
            "eur_rub": None,
            "btc_usd": None,
            "btc_rub": None,
            "source_fiat": "ЦБ РФ",
            "timestamp": time.strftime("%H:%M:%S, %d.%m.%Y"),
            "success": False
        }

        # 1. Fetch BTC price & fiat pairs from Blockchain.info (Ultra-fast & highly available)
        try:
            req = urllib.request.Request(
                "https://blockchain.info/ticker",
                headers={"User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=3.5) as res:
                b_ticker = json.loads(res.read().decode("utf-8"))
                if "USD" in b_ticker:
                    data["btc_usd"] = round(float(b_ticker["USD"]["last"]), 2)
                if "RUB" in b_ticker:
                    data["btc_rub"] = round(float(b_ticker["RUB"]["last"]), 2)
                
                # Implied market rates as immediate fallback
                if "RUB" in b_ticker and "USD" in b_ticker and b_ticker["USD"]["last"] > 0:
                    data["implied_usd"] = round(b_ticker["RUB"]["last"] / b_ticker["USD"]["last"], 2)
                if "RUB" in b_ticker and "EUR" in b_ticker and b_ticker["EUR"]["last"] > 0:
                    data["implied_eur"] = round(b_ticker["RUB"]["last"] / b_ticker["EUR"]["last"], 2)
        except Exception:
            pass

        # 2. Fetch CBR official rates for USD and EUR
        try:
            req = urllib.request.Request(
                "https://www.cbr-xml-daily.ru/daily_json.js",
                headers={"User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=3.5) as res:
                cbr = json.loads(res.read().decode("utf-8"))
                valute = cbr.get("Valute", {})
                if "USD" in valute:
                    data["usd_rub"] = round(float(valute["USD"]["Value"]), 2)
                if "EUR" in valute:
                    data["eur_rub"] = round(float(valute["EUR"]["Value"]), 2)
                data["source_fiat"] = "ЦБ РФ"
        except Exception:
            pass

        # Use implied rates if CBR failed
        if not data.get("usd_rub") and data.get("implied_usd"):
            data["usd_rub"] = data["implied_usd"]
            data["source_fiat"] = "Биржевой курс"
        if not data.get("eur_rub") and data.get("implied_eur"):
            data["eur_rub"] = data["implied_eur"]

        # 3. Fallback for BTC if Blockchain.info failed
        if not data.get("btc_usd"):
            # Try Coinbase
            try:
                req = urllib.request.Request(
                    "https://api.coinbase.com/v2/prices/spot?currency=USD",
                    headers={"User-Agent": "Mozilla/5.0"}
                )
                with urllib.request.urlopen(req, timeout=3.5) as res:
                    cb = json.loads(res.read().decode("utf-8"))
                    data["btc_usd"] = round(float(cb["data"]["amount"]), 2)
                    if data.get("usd_rub"):
                        data["btc_rub"] = round(data["btc_usd"] * data["usd_rub"], 2)
            except Exception:
                pass

        if not data.get("btc_usd"):
            # Try Gate.io
            try:
                req = urllib.request.Request(
                    "https://api.gateio.ws/api/v4/spot/tickers?currency_pair=BTC_USDT",
                    headers={"User-Agent": "Mozilla/5.0"}
                )
                with urllib.request.urlopen(req, timeout=3.5) as res:
                    g_data = json.loads(res.read().decode("utf-8"))
                    if isinstance(g_data, list) and len(g_data) > 0:
                        data["btc_usd"] = round(float(g_data[0]["last"]), 2)
                        if data.get("usd_rub"):
                            data["btc_rub"] = round(data["btc_usd"] * data["usd_rub"], 2)
            except Exception:
                pass

        if data.get("usd_rub") or data.get("btc_usd"):
            data["success"] = True
            self._cache = data
            self._last_fetch_time = now

        return data

    def format_rates_card(self, query: str = "") -> str:
        """Formats exchange rates and crypto into a modern card response, optionally tailored to the query."""
        r = self.get_rates()
        if not r.get("success"):
            return (
                "⚠️ **Курсы валют и криптовалют:**\n\n"
                "В данный момент не удалось связаться с серверами котировок ЦБ РФ и бирж. "
                "Попробуйте повторить запрос через несколько секунд."
            )

        q_lower = query.lower() if query else ""
        fiat_src = r.get("source_fiat", "ЦБ РФ")
        usd_line = f"`{r['usd_rub']} ₽`" if r.get('usd_rub') else "недоступно"
        eur_line = f"`{r['eur_rub']} ₽`" if r.get('eur_rub') else "недоступно"
        
        btc_usd = f"`${r['btc_usd']:,.2f}`".replace(",", " ") if r.get('btc_usd') else "недоступно"
        btc_rub = f"`{r['btc_rub']:,.2f} ₽`".replace(",", " ") if r.get('btc_rub') else ""

        btc_display = f"{btc_usd}"
        if btc_rub:
            btc_display += f" (~{btc_rub})"

        # Check if query is specifically about Bitcoin only
        is_only_btc = any(k in q_lower for k in ["биткоин", "биток", "btc"]) and not any(k in q_lower for k in ["доллар", "евро", "usd", "eur", "рубл"])
        # Check if query is specifically about USD only
        is_only_usd = any(k in q_lower for k in ["доллар", "usd", "бакс"]) and not any(k in q_lower for k in ["евро", "eur", "биткоин", "btc"])
        # Check if query is specifically about EUR only
        is_only_eur = any(k in q_lower for k in ["евро", "eur"]) and not any(k in q_lower for k in ["доллар", "usd", "биткоин", "btc"])

        if is_only_btc:
            header = f"🪙 **Актуальная цена Bitcoin (BTC):** {btc_display}"
        elif is_only_usd:
            header = f"💵 **Курс доллара к рублю (USD/RUB):** {usd_line} *({fiat_src})*"
        elif is_only_eur:
            header = f"💶 **Курс евро к рублю (EUR/RUB):** {eur_line} *({fiat_src})*"
        else:
            header = "📊 **Актуальные курсы валют и цена Bitcoin:**"

        lines = [
            header,
            "",
            f"• **Доллар США (USD/RUB):** {usd_line} *({fiat_src})*",
            f"• **Евро (EUR/RUB):** {eur_line} *({fiat_src})*",
            f"• **Биткоин (BTC/USD):** {btc_display}",
            "",
            f"⏱️ Данные обновлены по состоянию на: `{r.get('timestamp')}`"
        ]
        return "\n".join(lines)
