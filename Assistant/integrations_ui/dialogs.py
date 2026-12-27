"""Модальные окна инструкций, команд и полного журнала активности для раздела «Интеграции»."""

import os
from pathlib import Path
from typing import Dict, Any
import webbrowser

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QLineEdit,
    QDialog,
    QApplication,
)
from PySide6.QtCore import Qt, QSize

from smooth_scroll import SmoothScrollArea
from ui_theme import (
    create_svg_icon,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_GLOBE,
    SVG_COPY,
    SVG_FOLDER_OPEN,
    SVG_X,
)

from .common import (
    SVG_COPY,
    SVG_DISCORD,
    SVG_FOLDER_OPEN,
    SVG_GLOBE,
    SVG_GMAIL,
    SVG_REFRESH,
    SVG_TRASH,
    SVG_X,
    render_svg_pixmap,
)


class GmailInstructionDialog(QDialog):
    """
    Интерактивное модальное окно с подробной пошаговой инструкцией подключения Gmail к NoiraLimai:
    - Включение 2-этапной защиты (2FA)
    - Создание пароля приложения Google (16 символов)
    - Ввод реквизитов и проверка IMAP
    - Часто задаваемые вопросы и решение ошибок
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Инструкция по подключению Gmail к NoiraLimai")
        self.setFixedSize(720, 640)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #050507;
                border: 1px solid #22222A;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_GMAIL, "#8B5CF6", 24))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Инструкция по подключению Gmail к NoiraLimai")
        title.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Быстрая настройка за 4 простых шага через пароль приложения Google")
        sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton()
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.14);
                border-color: rgba(239, 68, 68, 0.35);
            }
        """)
        close_btn.clicked.connect(self.accept)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll Area for Content
        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        scroll_widget = QWidget()
        scroll_widget.setStyleSheet("background: transparent;")
        content_vbox = QVBoxLayout(scroll_widget)
        content_vbox.setContentsMargins(0, 4, 8, 4)
        content_vbox.setSpacing(10)

        # Step Builder Helper
        def add_step_card(step_num: str, step_title: str, text: str, hint: str = ""):
            card = QFrame()
            card.setStyleSheet("""
                QFrame {
                    background-color: #0B0B0E;
                    border: 1px solid #18181D;
                    border-radius: 10px;
                }
            """)
            cv = QVBoxLayout(card)
            cv.setContentsMargins(14, 10, 14, 10)
            cv.setSpacing(6)

            sh = QHBoxLayout()
            sbadge = QLabel(f"ШАГ {step_num}")
            sbadge.setStyleSheet("""
                background-color: rgba(139, 92, 246, 0.12);
                border: 1px solid rgba(139, 92, 246, 0.3);
                border-radius: 5px;
                color: #A78BFA;
                font-family: 'JetBrains Mono', 'Consolas', monospace;
                font-size: 10px;
                font-weight: 700;
                padding: 2px 8px;
            """)
            stitle = QLabel(step_title)
            stitle.setStyleSheet("color: #F4F4F5; font-size: 13px; font-weight: 600; background: transparent;")
            sh.addWidget(sbadge)
            sh.addWidget(stitle)
            sh.addStretch()
            cv.addLayout(sh)

            body = QLabel(text)
            body.setWordWrap(True)
            body.setStyleSheet("color: #A1A1AA; font-size: 12px; line-height: 1.4; background: transparent;")
            cv.addWidget(body)

            if hint:
                hlbl = QLabel(f"Примечание: <i>{hint}</i>")
                hlbl.setWordWrap(True)
                hlbl.setStyleSheet("color: #8B5CF6; font-size: 11px; background: transparent;")
                cv.addWidget(hlbl)

            content_vbox.addWidget(card)

        add_step_card(
            "1",
            "Включите 2-этапную аутентификацию (2FA) в Google",
            "Для подключения сторонних клиентов и автоматических агентов Google требует обязательную защиту аккаунта. "
            "Перейдите в настройки безопасности Google Аккаунта (Раздел «Безопасность» -> «Двухэтапная аутентификация») и включите ее, если она еще отключена.",
            "Без включенной 2-этапной защиты создание паролей приложений заблокировано политиками безопасности Google."
        )

        add_step_card(
            "2",
            "Создайте Пароль приложения (App Password)",
            "Основной пароль от аккаунта Google не принимает в целях безопасности. "
            "Перейдите на страницу создания паролей приложений Google (ссылка внизу), в поле названия введите <b>«NoiraLimai»</b> и нажмите кнопку <b>«Создать»</b>.<br>"
            "Google сгенерирует 16-значный персональный пароль из букв (например: <code>abcd efgh ijkl mnop</code>).",
            "Прямая ссылка: myaccount.google.com/apppasswords"
        )

        add_step_card(
            "3",
            "Вставьте почту и 16-значный пароль в NoiraLimai",
            "В карточке «3. Почта Gmail» введите ваш полный адрес электронной почты <b>username@gmail.com</b>, "
            "а в поле «Пароль приложения» вставьте сгенерированный 16-значный код. Пробелы между буквами можно не удалять — NoiraLimai автоматически их очистит.",
            "Пароль приложения сохраняется локально на вашем компьютере в защищенной конфигурации."
        )

        add_step_card(
            "4",
            "Проверьте соединение и включите мониторинг",
            "Нажмите кнопку <b>«Проверить подключение»</b>. NoiraLimai безопасно свяжется с сервером imap.gmail.com:993 и покажет число непрочитанных писем, а бейдж перейдет в статус <b>ПОДКЛЮЧЕНО</b>.<br>"
            "После этого включите чекбокс <b>«Включить фоновый мониторинг новых писем Gmail»</b> и нажмите <b>«Сохранить Gmail»</b>.",
            "Готово! Теперь при входящих письмах NoiraLimai мгновенно пришлет уведомление со сниппетом в диалог на ПК и вам в Telegram."
        )

        # FAQ & Security Card
        faq_card = QFrame()
        faq_card.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 10px;
            }
        """)
        fv = QVBoxLayout(faq_card)
        fv.setContentsMargins(14, 10, 14, 10)
        fv.setSpacing(6)

        ftitle = QLabel("Безопасность и частые вопросы (FAQ)")
        ftitle.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 700; background: transparent;")
        fv.addWidget(ftitle)

        faq_text = QLabel(
            "• <b>Помечаются ли письма прочитанными?</b> — Нет. Заголовки и текст проверяются в безопасном режиме <code>RFC822.PEEK</code>, поэтому в вашем телефоне или веб-версии письма остаются непрочитанными.<br>"
            "• <b>Куда приходят уведомления?</b> — В диалог NoiraLimai со звуковым сигналом и в ваш Telegram юзеру-хозяину бота (указанному в настройках интеграции).<br>"
            "• <b>Ошибка AUTHENTICATIONFAILED?</b> — Проверьте правильность email и убедитесь, что скопировали все 16 букв пароля приложения, а не основной пароль от учетной записи Google."
        )
        faq_text.setWordWrap(True)
        faq_text.setStyleSheet("color: #A1A1AA; font-size: 11px; line-height: 1.45; background: transparent;")
        fv.addWidget(faq_text)
        content_vbox.addWidget(faq_card)

        scroll.setWidget(scroll_widget)
        layout.addWidget(scroll, 1)

        # Bottom Action Bar
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(10)

        open_web_btn = QPushButton("Открыть Google App Passwords")
        open_web_btn.setIcon(create_svg_icon(SVG_GLOBE, "#FFFFFF", "#FFFFFF", 14))
        open_web_btn.setIconSize(QSize(14, 14))
        open_web_btn.setCursor(Qt.PointingHandCursor)
        open_web_btn.setFixedHeight(34)
        open_web_btn.setStyleSheet("""
            QPushButton {
                background-color: #8B5CF6;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover { background-color: #7C3AED; }
        """)
        open_web_btn.clicked.connect(self._open_google_link)
        btn_bar.addWidget(open_web_btn)

        copy_link_btn = QPushButton("Скопировать ссылку")
        copy_link_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14))
        copy_link_btn.setIconSize(QSize(14, 14))
        copy_link_btn.setCursor(Qt.PointingHandCursor)
        copy_link_btn.setFixedHeight(34)
        copy_link_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                font-weight: 500;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #18181E;
                border-color: #2E2E38;
                color: #FFFFFF;
            }
        """)
        copy_link_btn.clicked.connect(self._copy_link)
        btn_bar.addWidget(copy_link_btn)

        btn_bar.addStretch()

        ok_btn = QPushButton("Закрыть")
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setFixedHeight(34)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #A1A1AA;
                font-size: 12px;
                font-weight: 500;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #121217;
                color: #F4F4F5;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)

        layout.addLayout(btn_bar)

    def _open_google_link(self):
        webbrowser.open("https://myaccount.google.com/apppasswords")

    def _copy_link(self):
        QApplication.clipboard().setText("https://myaccount.google.com/apppasswords")


class DiscordInstructionDialog(QDialog):
    """
    Интерактивное модальное окно с пошаговой инструкцией по созданию Discord-бота:
    - Создание приложения в Discord Developer Portal
    - Получение Bot Token
    - Включение Privileged Gateway Intents (Message Content Intent)
    - Добавление бота на сервер через OAuth2 URL Generator
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Инструкция по подключению Discord-бота к NoiraLimai")
        self.setFixedSize(740, 680)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #050507;
                border: 1px solid #22222A;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_DISCORD, "#8B5CF6", 24))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Инструкция по подключению Discord-бота к NoiraLimai")
        title.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Пошаговое создание бота с музыкой, стримингом экрана и командами")
        sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton()
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.14);
                border-color: rgba(239, 68, 68, 0.35);
            }
        """)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll Area for steps
        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 8, 0)
        c_layout.setSpacing(10)

        # Шаг 1
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 1",
            title="Откройте портал разработчиков Discord",
            desc="Войдите в свою учетную запись Discord на портале разработчиков приложений. Все боты создаются бесплатно.",
            badge="PORTAL",
            color="#8B5CF6"
        ))

        # Action links row
        links_box = QHBoxLayout()
        links_box.setSpacing(10)
        open_btn = QPushButton("Открыть Discord Developer Portal")
        open_btn.setIcon(create_svg_icon(SVG_GLOBE, "#FFFFFF", "#FFFFFF", 14))
        open_btn.setIconSize(QSize(14, 14))
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.setFixedHeight(32)
        open_btn.setStyleSheet("""
            QPushButton {
                background-color: #8B5CF6;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 0 14px;
            }
            QPushButton:hover { background-color: #7C3AED; }
        """)
        open_btn.clicked.connect(self._open_discord_portal)
        links_box.addWidget(open_btn)

        copy_btn = QPushButton("Скопировать ссылку")
        copy_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14))
        copy_btn.setIconSize(QSize(14, 14))
        copy_btn.setCursor(Qt.PointingHandCursor)
        copy_btn.setFixedHeight(32)
        copy_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
            }
        """)
        copy_btn.clicked.connect(self._copy_portal_link)
        links_box.addWidget(copy_btn)
        links_box.addStretch()
        c_layout.addLayout(links_box)

        # Шаг 2
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 2",
            title="Создайте новое приложение (New Application)",
            desc="В правом верхнем углу нажмите синюю кнопку <b>«New Application»</b>. Введите имя помощницы (например, <b>NoiraLimai</b>), примите условия использования и нажмите <b>«Create»</b>.",
            badge="APPLICATION",
            color="#38bdf8"
        ))

        # Шаг 3
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 3",
            title="Вкладка «Bot» и получение токена (Bot Token)",
            desc="В левой колонке перейдите в раздел <b>«Bot»</b>. Под аватаркой бота нажмите кнопку <b>«Reset Token»</b>, подтвердите действие и нажмите <b>«Copy»</b>. Скопированный ключ — это токен управления вашим ботом.",
            badge="TOKEN",
            color="#ec4899"
        ))

        # Шаг 4
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 4",
            title="Включите Privileged Gateway Intents (Обязательно!)",
            desc="На той же вкладке <b>«Bot»</b> прокрутите страницу вниз до блока <b>«Privileged Gateway Intents»</b>.<br>"
                 "Включите 3 переключателя:<br>"
                 "• <b>PRESENCE INTENT</b> (статус онлайн)<br>"
                 "• <b>SERVER MEMBERS INTENT</b> (список участников)<br>"
                 "• <b>MESSAGE CONTENT INTENT</b> (чтение команд <code>!play</code>, <code>!screen</code> и др.)<br>"
                 "Нажмите зеленую кнопку <b>«Save Changes»</b> внизу страницы.",
            badge="ВАЖНО (INTENTS)",
            color="#f59e0b"
        ))

        # Шаг 5
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 5",
            title="Добавьте бота на ваш Discord-сервер (OAuth2)",
            desc="В левом меню откройте <b>«OAuth2» → «URL Generator»</b>:<br>"
                 "1. В поле <b>Scopes</b> отметьте галочки: <code>bot</code> и <code>applications.commands</code>.<br>"
                 "2. В появившемся блоке <b>Bot Permissions</b> отметьте: <code>Administrator</code> (или <i>Send Messages, Attach Files, Connect, Speak</i>).<br>"
                 "3. Скопируйте ссылку в самом низу страницы (GENERATED URL), откройте в браузере и выберите ваш сервер Discord.",
            badge="INVITE",
            color="#8b5cf6"
        ))

        # Шаг 6
        c_layout.addWidget(self._build_step_card(
            step_num="ШАГ 6",
            title="Вставьте токен в NoiraLimai и нажмите «Запустить бота»",
            desc="Вставьте скопированный токен в поле ниже, включите галочку <b>«Включить интеграцию»</b> и нажмите кнопку <b>«Запустить бота»</b>. Бот сразу появится на вашем сервере онлайн!",
            badge="ГОТОВО",
            color="#10B981"
        ))

        # FAQ Card
        faq_frame = QFrame()
        faq_frame.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 10px;
                padding: 12px 14px;
            }
        """)
        f_layout = QVBoxLayout(faq_frame)
        f_layout.setContentsMargins(10, 8, 10, 8)
        f_layout.setSpacing(6)

        faq_title = QLabel("Безопасность и возможности:")
        faq_title.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 700;")
        f_layout.addWidget(faq_title)

        faq_text = QLabel(
            "• <b>Трансляция экрана:</b> бот умеет делать мгновенные снимки экрана (<code>!screen</code>), записывать клипы (<code>!clip 5</code>) и запускать живой веб-стрим (<code>!livestream</code>). Все работает в фоновом режиме, не отвлекая вас от игр (CS2).<br>"
            "• <b>Музыка в войсе:</b> поддерживает треки и стримы из YouTube, SoundCloud, веб-радио и прямые ссылки (<code>!play</code>, <code>!pause</code>, <code>!skip</code>, <code>!volume</code>).<br>"
            "• <b>Безопасность:</b> токен бота хранится локально на вашем ПК в зашифрованном виде и никогда не передается третьим лицам."
        )
        faq_text.setWordWrap(True)
        faq_text.setStyleSheet("color: #A1A1AA; font-size: 11px; line-height: 1.4;")
        f_layout.addWidget(faq_text)
        c_layout.addWidget(faq_frame)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # Bottom Button Bar
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        ok_btn = QPushButton("Понятно, закрыть")
        ok_btn.setFixedSize(160, 34)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
                border: 1px solid #2E2E38;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)
        layout.addLayout(btn_bar)

    def _build_step_card(self, step_num: str, title: str, desc: str, badge: str, color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 10px;
                padding: 10px 14px;
            }
        """)
        l = QVBoxLayout(card)
        l.setContentsMargins(12, 10, 12, 10)
        l.setSpacing(4)

        top_row = QHBoxLayout()
        num_lbl = QLabel(f"<b>{step_num}:</b> {title}")
        num_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 700;")
        top_row.addWidget(num_lbl)
        top_row.addStretch()

        b_lbl = QLabel(badge)
        b_lbl.setStyleSheet(f"""
            background-color: rgba(139, 92, 246, 0.12);
            border: 1px solid {color};
            border-radius: 4px;
            color: {color};
            font-family: 'JetBrains Mono', 'Consolas', monospace;
            font-size: 9px;
            font-weight: 700;
            padding: 2px 6px;
        """)
        top_row.addWidget(b_lbl)
        l.addLayout(top_row)

        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px; line-height: 1.4;")
        l.addWidget(desc_lbl)

        return card

    def _open_discord_portal(self):
        webbrowser.open("https://discord.com/developers/applications")

    def _copy_portal_link(self):
        QApplication.clipboard().setText("https://discord.com/developers/applications")


class DiscordCommandsDialog(QDialog):
    """
    Модальное окно со справочником команд Discord-бота NoiraLimai.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Справочник команд Discord-бота NoiraLimai")
        self.setFixedSize(700, 620)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        main_frame = QFrame(self)
        main_frame.setObjectName("MainDialog")
        main_frame.setStyleSheet("""
            QFrame#MainDialog {
                background-color: #050507;
                border: 1px solid #22222A;
                border-radius: 14px;
            }
        """)
        root.addWidget(main_frame)
        layout = QVBoxLayout(main_frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(SVG_DISCORD, "#8B5CF6", 24))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Список команд Discord-бота NoiraLimai")
        title.setStyleSheet("color: #F4F4F5; font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("Команды для управления музыкой, трансляции экрана и системных действий")
        sub.setStyleSheet("color: #71717A; font-size: 11px; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        close_btn = QPushButton()
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setIcon(create_svg_icon(SVG_X, "#A1A1AA", "#F4F4F5", 14))
        close_btn.setIconSize(QSize(14, 14))
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.14);
                border-color: rgba(239, 68, 68, 0.35);
            }
        """)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Scroll
        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 8, 0)
        c_layout.setSpacing(12)

        # 0. Безопасность и Авторизация
        c_layout.addWidget(self._build_category_box("Безопасность и защита мастер-паролем", [
            ("!auth <пароль> / <пароль в ЛС>", "Подтвердить доступ к ПК мастер-паролем (как в Telegram)"),
            ("!lock / !logout", "Заблокировать сессию и отозвать доступ к управлению ПК"),
            ("!authstatus / !whoami", "Проверить текущий статус авторизации пользователя"),
            ("!authlist", "Посмотреть список авторизованных Discord-пользователей"),
            ("!authrevoke <ID/@юзер>", "Отозвать доступ у конкретного пользователя")
        ], color="#EF4444"))

        # 1. Музыка
        c_layout.addWidget(self._build_category_box("Музыка в голосовом канале (Для всех)", [
            ("!play <название/ссылка>", "Включить музыку из YouTube, SoundCloud, радио или по ссылке"),
            ("!pause / !resume", "Приостановить или возобновить воспроизведение"),
            ("!skip", "Пропустить текущий трек и включить следующий из очереди"),
            ("!stop", "Остановить воспроизведение и полностью очистить очередь"),
            ("!queue", "Посмотреть список следующих треков в очереди"),
            ("!nowplaying", "Информация о текущей песне и авторе"),
            ("!volume <0-100>", "Установить громкость воспроизведения бота"),
            ("!cpl <название> / !create playlist", "Создать плейлист (названия треков вводятся в чат)"),
            ("!spl / !save playlist", "Сохранить созданный плейлист после ввода треков"),
            ("!pl <название> / !playlist", "Включить сохраненный плейлист в голосовом канале"),
            ("!pls / !playlists", "Посмотреть список всех доступных плейлистов"),
            ("!join / !leave", "Подключить или отключить бота от голосового канала")
        ], color="#8B5CF6"))

        # 2. Экран и Стриминг
        c_layout.addWidget(self._build_category_box("Трансляция экрана и клипы (Владелец)", [
            ("!screen", "[Владелец] Мгновенный снимок экрана хоста (CS2, рабочий стол) в высоком качестве"),
            ("!clip [3-15]", "[Владелец] Записать короткий видеоклип экрана в MP4 и отправить в чат"),
            ("!livestream", "[Владелец] Запустить сервер живой веб-трансляции экрана (30 кадров/сек)"),
            ("!stopstream", "[Владелец] Остановить сервер живой веб-трансляции экрана"),
            ("!watch [интервал]", "[Владелец] Непрерывный мониторинг экрана в чате каждые N секунд"),
            ("!unwatch", "[Владелец] Остановить режим непрерывного мониторинга экрана")
        ], color="#A78BFA"))

        # 3. Состояние ПК и ИИ
        c_layout.addWidget(self._build_category_box("Состояние ПК и управление (Владелец)", [
            ("!status", "[Владелец] Показать процессор (CPU), видеокарту (GPU), память и активную игру"),
            ("!chat <вопрос>", "[Владелец] Задать вопрос искусственному интеллекту помощницы NoiraLimai"),
            ("!say <текст>", "[Владелец] Произнести текст вслух через колонки компьютера (TTS)"),
            ("!help", "Показать подробную справку по командам бота в Discord")
        ], color="#10B981"))

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # Bottom
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        ok_btn = QPushButton("Закрыть")
        ok_btn.setFixedSize(140, 34)
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
            }
        """)
        ok_btn.clicked.connect(self.accept)
        btn_bar.addWidget(ok_btn)
        layout.addLayout(btn_bar)

    def _build_category_box(self, title: str, commands_list: list, color: str) -> QFrame:
        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 10px;
                padding: 10px 14px;
            }
        """)
        l = QVBoxLayout(frame)
        l.setContentsMargins(12, 10, 12, 10)
        l.setSpacing(6)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(f"color: {color}; font-size: 13px; font-weight: 700;")
        l.addWidget(t_lbl)

        for cmd, desc in commands_list:
            row = QHBoxLayout()
            row.setSpacing(8)
            cmd_lbl = QLabel(cmd)
            cmd_lbl.setStyleSheet("color: #F4F4F5; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px; font-weight: 600; background-color: #121217; border: 1px solid #18181D; border-radius: 4px; padding: 2px 6px;")
            desc_lbl = QLabel(desc)
            desc_lbl.setStyleSheet("color: #A1A1AA; font-size: 11px;")
            desc_lbl.setWordWrap(True)
            row.addWidget(cmd_lbl)
            row.addWidget(desc_lbl, 1)
            l.addLayout(row)

        return frame


class BotActivityLogViewerDialog(QDialog):
    """
    Модальное окно для полноразмерного просмотра истории действий и логов бота
    (Discord или Telegram) с поиском, фильтрацией по категориям и копированием.
    """
    def __init__(self, bot_title: str, bot_type: str, service: Any, parent=None):
        super().__init__(parent)
        self.bot_title = bot_title
        self.bot_type = bot_type.lower()
        self.service = service
        self._current_cat = "all"
        self._search_text = ""
        self.setWindowTitle(f"Журнал действий — {bot_title}")
        self.resize(780, 560)
        self.setStyleSheet("""
            QDialog {
                background-color: #050507;
                color: #F4F4F5;
            }
        """)
        self._build_ui()
        self._refresh_list()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        t_lbl = QLabel(f"Полный журнал: {self.bot_title}")
        t_lbl.setStyleSheet("color: #F4F4F5; font-size: 17px; font-weight: 700;")
        sub_lbl = QLabel("История последних действий, вызовов команд, подключений и системных событий бота")
        sub_lbl.setStyleSheet("color: #71717A; font-size: 11px;")
        title_box.addWidget(t_lbl)
        title_box.addWidget(sub_lbl)
        hdr.addLayout(title_box)
        hdr.addStretch()

        refresh_btn = QPushButton("Обновить")
        refresh_btn.setIcon(create_svg_icon(SVG_REFRESH, "#E4E4E7", "#FFFFFF", 13))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setFixedHeight(30)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 11px;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
            }
        """)
        refresh_btn.clicked.connect(self._refresh_list)
        hdr.addWidget(refresh_btn)
        layout.addLayout(hdr)

        # Filter and Search bar
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск по названию, пользователю или параметрам...")
        self.search_input.setFixedHeight(34)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #08080A;
                border: 1px solid #1E1E24;
                border-radius: 8px;
                color: #F4F4F5;
                padding: 0 10px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #8B5CF6;
            }
        """)
        self.search_input.textChanged.connect(self._on_search_changed)
        filter_bar.addWidget(self.search_input, 1)

        # Categories
        cat_pills = [("Все", "all")]
        if self.bot_type == "discord":
            cat_pills.extend([("Музыка", "music"), ("Войс", "voice"), ("Команды", "command"), ("Приложение", "bridge"), ("Доступ", "auth"), ("Система", "system")])
        else:
            cat_pills.extend([("Команды", "command"), ("Система", "system"), ("Доступ", "auth"), ("Приложение", "bridge"), ("Файлы", "file")])

        self.cat_btns = {}
        for c_lbl, c_val in cat_pills:
            b = QPushButton(c_lbl)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            self._style_cat_btn(b, active=(c_val == "all"))
            b.clicked.connect(lambda ch, v=c_val: self._on_cat_selected(v))
            self.cat_btns[c_val] = b
            filter_bar.addWidget(b)

        layout.addLayout(filter_bar)

        # Scroll area for items
        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("""
            QScrollArea {
                background-color: #0B0B0E;
                border: 1px solid #18181D;
                border-radius: 10px;
            }
        """)
        self.list_container = QWidget()
        self.list_container.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(12, 12, 12, 12)
        self.list_layout.setSpacing(6)
        self.list_layout.addStretch()
        self.scroll.setWidget(self.list_container)
        layout.addWidget(self.scroll, 1)

        # Bottom Bar
        btm = QHBoxLayout()
        btm.setSpacing(10)

        open_file_btn = QPushButton("Открыть лог на диске")
        open_file_btn.setIcon(create_svg_icon(SVG_FOLDER_OPEN, "#E4E4E7", "#FFFFFF", 14))
        open_file_btn.setIconSize(QSize(14, 14))
        open_file_btn.setCursor(Qt.PointingHandCursor)
        open_file_btn.setFixedHeight(32)
        open_file_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
            }
        """)
        open_file_btn.clicked.connect(self._open_file_on_disk)
        btm.addWidget(open_file_btn)

        copy_btn = QPushButton("Скопировать журнал")
        copy_btn.setIcon(create_svg_icon(SVG_COPY, "#E4E4E7", "#FFFFFF", 14))
        copy_btn.setIconSize(QSize(14, 14))
        copy_btn.setCursor(Qt.PointingHandCursor)
        copy_btn.setFixedHeight(32)
        copy_btn.setStyleSheet("""
            QPushButton {
                background-color: #121217;
                border: 1px solid #22222A;
                border-radius: 8px;
                color: #E4E4E7;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: #18181E;
                color: #FFFFFF;
            }
        """)
        copy_btn.clicked.connect(self._copy_all_to_clipboard)
        btm.addWidget(copy_btn)

        clear_btn = QPushButton("Очистить")
        clear_btn.setIcon(create_svg_icon(SVG_TRASH, "#EF4444", "#FFFFFF", 14))
        clear_btn.setIconSize(QSize(14, 14))
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setFixedHeight(32)
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12);
                border: 1px solid rgba(239, 68, 68, 0.25);
                border-radius: 8px;
                color: #EF4444;
                font-size: 12px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.22);
                color: #FFFFFF;
            }
        """)
        clear_btn.clicked.connect(self._clear_log)
        btm.addWidget(clear_btn)

        btm.addStretch()

        close_btn = QPushButton("Закрыть")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setFixedSize(120, 32)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #8B5CF6;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #7C3AED;
            }
        """)
        close_btn.clicked.connect(self.accept)
        btm.addWidget(close_btn)

        layout.addLayout(btm)

    def _style_cat_btn(self, btn: QPushButton, active: bool):
        if active:
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #8B5CF6;
                    border: none;
                    border-radius: 6px;
                    color: #FFFFFF;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 0 10px;
                }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #121217;
                    border: 1px solid #22222A;
                    border-radius: 6px;
                    color: #A1A1AA;
                    font-size: 11px;
                    padding: 0 10px;
                }
                QPushButton:hover {
                    background-color: #18181E;
                    color: #F4F4F5;
                }
            """)

    def _on_cat_selected(self, cat: str):
        self._current_cat = cat
        for c, b in self.cat_btns.items():
            self._style_cat_btn(b, active=(c == cat))
        self._refresh_list()

    def _on_search_changed(self, text: str):
        self._search_text = text.strip().lower()
        self._refresh_list()

    def _refresh_list(self):
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        events = []
        if hasattr(self.service, "get_activity_log"):
            events = self.service.get_activity_log(limit=100, category=self._current_cat)

        if self._search_text:
            filtered = []
            for ev in events:
                haystack = f"{ev.get('title', '')} {ev.get('details', '')} {ev.get('user', '')} {ev.get('server', '')} {ev.get('channel', '')}".lower()
                if self._search_text in haystack:
                    filtered.append(ev)
            events = filtered

        if not events:
            lbl = QLabel("(Журнал пуст или нет событий, подходящих под фильтр)")
            lbl.setStyleSheet("color: #64748b; font-style: italic; font-size: 12px; padding: 20px 0; text-align: center;")
            lbl.setAlignment(Qt.AlignCenter)
            self.list_layout.insertWidget(0, lbl)
            return

        for ev in events:
            card = self._build_event_card(ev)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    def _build_event_card(self, ev: Dict[str, Any]) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #08080A;
                border: 1px solid #18181D;
                border-radius: 8px;
            }
            QFrame:hover {
                border: 1px solid #272730;
                background-color: #121217;
            }
        """)
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(10, 8, 10, 8)
        c_lay.setSpacing(4)

        top_r = QHBoxLayout()
        top_r.setSpacing(8)

        # Time
        time_lbl = QLabel(f"[{ev.get('time', ev.get('datetime', '')[:8])}]")
        time_lbl.setStyleSheet("color: #71717A; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 11px;")
        top_r.addWidget(time_lbl)

        # Category Badge
        cat = ev.get("category", "info").lower()
        cat_colors = {
            "music": ("#A78BFA", "rgba(139, 92, 246, 0.14)", "МУЗЫКА"),
            "voice": ("#10B981", "rgba(16, 185, 129, 0.14)", "ВОЙС"),
            "command": ("#10B981", "rgba(16, 185, 129, 0.14)", "КОМАНДА"),
            "bridge": ("#F59E0B", "rgba(245, 158, 11, 0.14)", "МОСТ"),
            "auth": ("#EF4444", "rgba(239, 68, 68, 0.14)", "ДОСТУП"),
            "system": ("#A1A1AA", "rgba(161, 161, 170, 0.12)", "СИСТЕМА"),
            "file": ("#10B981", "rgba(16, 185, 129, 0.14)", "ФАЙЛ"),
        }
        fg, bg, label = cat_colors.get(cat, ("#A1A1AA", "rgba(161, 161, 170, 0.12)", cat.upper()))
        cat_badge = QLabel(label)
        cat_badge.setStyleSheet(f"color: {fg}; background-color: {bg}; border-radius: 4px; padding: 2px 6px; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; font-weight: 700;")
        top_r.addWidget(cat_badge)

        # Title
        t_text = ev.get("title", "")
        title_lbl = QLabel(t_text)
        title_lbl.setStyleSheet("color: #F4F4F5; font-size: 12px; font-weight: 600;")
        top_r.addWidget(title_lbl, 1)

        # Status
        status = ev.get("status", "success")
        st_text = "OK" if status == "success" else ("INFO" if status == "info" else ("WARN" if status == "warning" else "ERR"))
        st_fg = "#10B981" if status == "success" else ("#A1A1AA" if status == "info" else ("#F59E0B" if status == "warning" else "#EF4444"))
        st_bg = "rgba(16, 185, 129, 0.12)" if status == "success" else ("rgba(161, 161, 170, 0.12)" if status == "info" else ("rgba(245, 158, 11, 0.12)" if status == "warning" else "rgba(239, 68, 68, 0.12)"))
        st_lbl = QLabel(st_text)
        st_lbl.setStyleSheet(f"color: {st_fg}; background-color: {st_bg}; border-radius: 4px; padding: 2px 6px; font-family: 'JetBrains Mono', 'Consolas', monospace; font-size: 10px; font-weight: 700;")
        top_r.addWidget(st_lbl)

        c_lay.addLayout(top_r)

        # Details row
        det_parts = []
        if ev.get("details"):
            det_parts.append(ev.get("details"))
        if ev.get("user"):
            det_parts.append(f"Пользователь: {ev.get('user')}")
        if ev.get("server"):
            det_parts.append(f"Сервер: {ev.get('server')}")
        if ev.get("channel"):
            det_parts.append(f"#{ev.get('channel')}")

        if det_parts:
            det_lbl = QLabel(" • ".join(det_parts))
            det_lbl.setStyleSheet("color: #71717A; font-size: 11px;")
            det_lbl.setWordWrap(True)
            c_lay.addWidget(det_lbl)

        return card

    def _open_file_on_disk(self):
        if hasattr(self.service, "get_activity_log_path"):
            p = self.service.get_activity_log_path()
            if p and Path(p).exists():
                try:
                    os.startfile(str(p))
                except Exception as e:
                    print(f"Ошибка открытия файла: {e}")

    def _copy_all_to_clipboard(self):
        if hasattr(self.service, "get_activity_log_path"):
            p = self.service.get_activity_log_path()
            if p and Path(p).exists():
                try:
                    txt = Path(p).read_text(encoding="utf-8")
                    QApplication.clipboard().setText(txt)
                except Exception:
                    pass

    def _clear_log(self):
        if hasattr(self.service, "clear_activity_log"):
            self.service.clear_activity_log()
            self._refresh_list()
