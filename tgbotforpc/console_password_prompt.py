"""
console_password_prompt.py — Интерактивная консоль ввода мастер-пароля для ПК
==============================================================================
Позволяет пользователю ввести мастер-пароль прямо на ПК в консоли,
чтобы подтвердить запрос из Telegram без раскрытия пароля в общих группах.
"""

import sys
import json
import time
from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
CONFIG_FILE = BASE_DIR / "bot_config.json"
BRIDGE_FILE = BASE_DIR / "control_bridge.json"
DIALOG_BRIDGE_FILE = BASE_DIR / "dialog_bridge.json"

def main():
    print("=" * 64)
    print("   PC ASSISTANT — ВВОД МАСТЕР-ПАРОЛЯ ПОДТВЕРЖДЕНИЯ ДОСТУПА")
    print("=" * 64)
    print("  Используйте эту консоль на ПК, чтобы подтвердить доступ,")
    print("  не раскрывая мастер-пароль в общих группах Telegram.")
    print("=" * 64)
    print()

    # Считываем текущий пароль
    current_pw = ""
    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            current_pw = cfg.get("master_password", "").strip()
        except Exception:
            pass

    if not current_pw:
        print("❌ Ошибка: мастер-пароль еще не установлен на ПК!")
        print("   Установите мастер-пароль в приложении NoiraLimai (раздел «Интеграции»).")
        input("\nНажмите Enter для выхода...")
        return

    # Проверяем недавний запрос доступа в dialog_bridge.json
    pending_info = None
    if DIALOG_BRIDGE_FILE.exists():
        try:
            events = json.loads(DIALOG_BRIDGE_FILE.read_text(encoding="utf-8"))
            for ev in reversed(events):
                if ev.get("command") == "access_requested" and ev.get("status") == "pending":
                    pending_info = ev.get("details", {})
                    break
        except Exception:
            pass

    if pending_info:
        chat = pending_info.get("chat_title") or pending_info.get("chat_id")
        cmd = pending_info.get("command")
        sender = pending_info.get("sender_id")
        print(f"⚡ [ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ] Команда: «{cmd}» в чате «{chat}» (от ID {sender})")
        print()

    while True:
        try:
            pw = input("🔑 Введите мастер-пароль подтверждения доступа: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nОтменено.")
            return

        if not pw:
            continue

        if pw == current_pw:
            try:
                BRIDGE_FILE.write_text(json.dumps({"action": "grant_access"}), encoding="utf-8")
                print("\n✅ [УСПЕХ] Мастер-пароль подтвержден!")
                print("   Команда из Telegram разрешена и выполняется на ПК.")
                print("   Доступ чату/пользователю успешно открыт.")
            except Exception as e:
                print(f"\n❌ Ошибка отправки сигнала: {e}")
            
            time.sleep(2.5)
            break
        else:
            print("❌ Неверный пароль! Попробуйте снова (или Ctrl+C для отмены).\n")

if __name__ == "__main__":
    main()
