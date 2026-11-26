"""
network_service.py - Служба проверки IP-адресов и сетевого подключения для ПК-Помощника.
Позволяет пользователю в диалоге быстро узнать:
- Внешний публичный IP-адрес (Public IPv4/IPv6)
- Геолокацию IP и интернет-провайдера (ISP / Организацию)
- Локальный IP-адрес в домашней/рабочей сети (LAN)
- Список активных сетевых адаптеров (Ethernet, Wi-Fi, VPN)
- Статус сетевого подключения к интернету
"""

import time
import socket
import urllib.request
import json
import logging
import sys
from pathlib import Path
from typing import Dict, Any, List, Optional
import psutil

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.system_event_hub import emit_probe

logger = logging.getLogger("NetworkService")


class NetworkService:
    """Сервис проверки IP-адреса и сетевой конфигурации системы."""

    CACHE_TTL_SECONDS = 60  # Кэш внешнего IP на 60 секунд для быстродействия

    def __init__(self):
        self._cached_external_ip: Optional[Dict[str, Any]] = None
        self._cache_time: float = 0.0

    def get_local_ip(self) -> str:
        """Возвращает основной локальный IP-адрес компьютера."""
        # 1. Попытка определить IP через исходящее UDP подключение
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                return ip
        except Exception:
            pass

        # 2. Поиск среди физических адаптеров
        try:
            for iface, addrs in psutil.net_if_addrs().items():
                for a in addrs:
                    if a.family == socket.AF_INET and not a.address.startswith("127."):
                        if not a.address.startswith("169.254."):
                            return a.address
        except Exception:
            pass

        return "127.0.0.1"

    def get_network_adapters(self) -> List[Dict[str, str]]:
        """Возвращает список всех активных сетевых адаптеров и их IPv4 адресов."""
        adapters = []
        try:
            for iface, addrs in psutil.net_if_addrs().items():
                for a in addrs:
                    if a.family == socket.AF_INET and not a.address.startswith("127."):
                        if not a.address.startswith("169.254."):  # Пропускаем APIPA (автоназначенные)
                            adapters.append({"name": iface, "ip": a.address})
        except Exception as e:
            logger.warning(f"Ошибка получения сетевых адаптеров: {e}")
        return adapters

    def get_external_ip_info(self, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Запрашивает информацию о внешнем IP-адресе (ip-api.com, fallback ipinfo.io, ipify).
        Возвращает словарь с ip, city, region, country, isp, org.
        """
        now = time.time()
        if not force_refresh and self._cached_external_ip and (now - self._cache_time < self.CACHE_TTL_SECONDS):
            return self._cached_external_ip

        # 1. Запрос к ip-api.com (на русском языке)
        emit_probe("Внешний IP (ip-api.com)", "start", "Запрос внешнего адреса и провайдера", component="NetworkService")
        try:
            req = urllib.request.Request("http://ip-api.com/json/?lang=ru", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("status") == "success":
                    info = {
                        "ip": data.get("query", ""),
                        "city": data.get("city", ""),
                        "region": data.get("regionName", ""),
                        "country": data.get("country", ""),
                        "isp": data.get("isp", ""),
                        "org": data.get("org", ""),
                        "timezone": data.get("timezone", ""),
                        "online": True
                    }
                    self._cached_external_ip = info
                    self._cache_time = now
                    emit_probe("Внешний IP (ip-api.com)", "success", f"IP: {info['ip']} ({info['city']})", component="NetworkService")
                    return info
        except Exception as e:
            logger.warning(f"Ошибка ip-api.com: {e}")
            emit_probe("Внешний IP (ip-api.com)", "warning", str(e), component="NetworkService")

        # 2. Fallback: ipinfo.io
        emit_probe("Внешний IP (ipinfo.io)", "start", "Резервный запрос", component="NetworkService")
        try:
            req = urllib.request.Request("https://ipinfo.io/json", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ip"):
                    info = {
                        "ip": data.get("ip", ""),
                        "city": data.get("city", ""),
                        "region": data.get("region", ""),
                        "country": data.get("country", ""),
                        "isp": data.get("org", ""),
                        "org": data.get("org", ""),
                        "timezone": data.get("timezone", ""),
                        "online": True
                    }
                    self._cached_external_ip = info
                    self._cache_time = now
                    emit_probe("Внешний IP (ipinfo.io)", "success", f"IP: {info['ip']} ({info['city']})", component="NetworkService")
                    return info
        except Exception as e:
            logger.warning(f"Ошибка ipinfo.io: {e}")
            emit_probe("Внешний IP (ipinfo.io)", "warning", str(e), component="NetworkService")

        # 3. Fallback: api.ipify.org (только IP)
        emit_probe("Внешний IP (api.ipify.org)", "start", "Резервный запрос", component="NetworkService")
        try:
            req = urllib.request.Request("https://api.ipify.org?format=json", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ip"):
                    info = {
                        "ip": data.get("ip", ""),
                        "city": "",
                        "region": "",
                        "country": "",
                        "isp": "",
                        "org": "",
                        "timezone": "",
                        "online": True
                    }
                    self._cached_external_ip = info
                    self._cache_time = now
                    return info
        except Exception as e:
            logger.warning(f"Ошибка ipify: {e}")

        return {
            "ip": "",
            "city": "",
            "region": "",
            "country": "",
            "isp": "",
            "org": "",
            "timezone": "",
            "online": False
        }

    def format_ip_card(self, force_refresh: bool = False) -> str:
        """
        Форматирует карточку с информацией об IP-адресе для диалога.
        """
        ext_info = self.get_external_ip_info(force_refresh=force_refresh)
        local_ip = self.get_local_ip()
        adapters = self.get_network_adapters()
        comp_name = socket.gethostname().upper() if socket.gethostname() else "ПК"

        lines = ["🌐 **ИНФОРМАЦИЯ О СЕТИ И IP-АДРЕСЕ:**\n"]

        # Внешний IP
        if ext_info.get("online") and ext_info.get("ip"):
            lines.append(f"• 🌍 **Внешний IP (Public):** `{ext_info['ip']}`")
            
            # Провайдер / Организация
            isp = ext_info.get("isp") or ext_info.get("org")
            if isp:
                lines.append(f"• 🏢 **Интернет-провайдер:** {isp}")

            # Геолокация
            loc_parts = []
            if ext_info.get("city"):
                loc_parts.append(f"г. {ext_info['city']}")
            if ext_info.get("region") and ext_info.get("region") != ext_info.get("city"):
                loc_parts.append(ext_info['region'])
            if ext_info.get("country"):
                loc_parts.append(ext_info['country'])
            if loc_parts:
                lines.append(f"• 📍 **Геолокация IP:** {', '.join(loc_parts)}")
            
            if ext_info.get("timezone"):
                lines.append(f"• 🕒 **Часовой пояс сети:** {ext_info['timezone']}")
        else:
            lines.append("• ⚠️ **Внешний IP (Public):** Не удалось определить (проверьте подключение к интернету)")

        lines.append("")

        # Локальный IP и сетевые адаптеры
        lines.append(f"• 💻 **Основной локальный IP (LAN):** `{local_ip}`")
        lines.append(f"• 🖥️ **Имя компьютера в сети:** `{comp_name}`")

        # Список адаптеров
        if adapters:
            adapter_lines = []
            for ad in adapters:
                adapter_lines.append(f"`{ad['name']}`: `{ad['ip']}`")
            lines.append(f"• 🔌 **Активные сетевые адаптеры:** {', '.join(adapter_lines)}")

        # Статус
        status_text = "Подключено к интернету ✅" if ext_info.get("online") else "Локальная сеть / Офлайн ⚠️"
        lines.append(f"• 📡 **Статус соединения:** {status_text}")

        return "\n".join(lines)


# Глобальный инстанс сервиса
network_service = NetworkService()
