# ==========================================
# 1. УСТАНОВКА БИБЛИОТЕК
# ==========================================
!pip install requests signalrcore-async websockets==10.4 msgpack nest_asyncio

# ==========================================
# 2. ИМПОРТЫ И НАСТРОЙКА ОКРУЖЕНИЯ
# ==========================================
import asyncio
import logging
import json
import sys
import nest_asyncio
import random
import re
from signalrcore.hub_connection_builder import HubConnectionBuilder
from signalrcore.protocol.messagepack_protocol import MessagePackHubProtocol

# Применяем патч для разрешения вложенных циклов событий в Colab
nest_asyncio.apply()

# --- Конфигурация и константы ---
PLAYER_ROLE = "Showman"
PLAYER_SEX = "Male"
USER_NAME_PREFIX = "jules_bot_"
BASE_SERVER_URI = "wss://content.vladimirkhil.com:8080"
VERDICT_CORRECT = "1"
VERDICT_INCORRECT = "0"


# --- Настройка логгирования ---
def setup_logging():
    log_formatter = logging.Formatter('%(asctime)s - [%(name)s] - %(levelname)s - %(message)s')
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(log_formatter)
        root_logger.addHandler(console_handler)

    logging.getLogger("signalrcore").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("SIGameBot").setLevel(logging.INFO)

class SIGameBot:
    def __init__(self):
        self._logger = logging.getLogger("SIGameBot")
        self.connection = None
        self.user_name = f"{USER_NAME_PREFIX}{random.randint(1, 999):03d}"
        self.game_joined = asyncio.Event()
        self.connection_opened = asyncio.Event()
        self.connection_error = None
        self.join_success = False

    def on_open(self):
        self._logger.info("Соединение с сервером установлено.")
        self.connection_opened.set()

    def handle_error(self, error):
        self.connection_error = error
        self._logger.error(f"Произошла ошибка подключения: {error}", exc_info=False)
        if not self.connection_opened.is_set(): self.connection_opened.set()
        if not self.game_joined.is_set(): self.game_joined.set()

    def on_join_game_result(self, response_message):
        self._logger.info(f"Получен сырой ответ от JoinGame: {response_message}")
        try:
            payload = getattr(response_message, 'result', None)
            response_dict = payload[0] if isinstance(payload, list) and len(payload) > 0 else {}
            if response_dict.get("IsSuccess", False):
                self._logger.info("УСПЕХ: Бот успешно присоединился к игре! Он останется в сети.")
                self.join_success = True
            else:
                error_type = response_dict.get('ErrorType', 'Unknown')
                self._logger.error(f"ОШИБКА: Не удалось присоединиться к игре. Причина: {error_type}")
                self.join_success = False
        except Exception as e:
            self._logger.error(f"Исключение при обработке ответа JoinGame: {e}", exc_info=True)
            self.join_success = False
        finally:
            self.game_joined.set()

    def on_receive(self, data):
        """Обрабатывает входящие сообщения и реализует логику ведущего."""
        try:
            if not isinstance(data, list) or not data:
                return

            message_text = data[0].get('Text', '')
            if not message_text:
                return

            self._logger.debug(f"Получено сообщение: {message_text}")

            parts = message_text.split('\n')
            command = parts[0]
            args = dict(arg.split('=', 1) for arg in parts[1:] if '=' in arg)

            if command == "ATOM" and args.get("Type") == "Answer":
                player = args.get("Sender", "Неизвестный игрок")
                answer = args.get("Text", "Пустой ответ")
                print("\n" + "="*30)
                print(f"❗ Игрок '{player}' отвечает: {answer}")
                print("Введите вердикт: '1' - верно, '0' - неверно")
                print("="*30)

        except Exception as e:
            self._logger.error(f"Ошибка при обработке сообщения от сервера: {e}", exc_info=True)

    def send_verdict(self, verdict):
        """Отправляет вердикт на сервер."""
        if verdict not in [VERDICT_CORRECT, VERDICT_INCORRECT]:
            print("Неверный ввод. Пожалуйста, введите '1' или '0'.")
            return

        try:
            self._logger.info(f"Отправка вердикта: {verdict}")
            payload = [{"Text": verdict, "IsSystem": True, "Sender": self.user_name, "Receiver": "@"}]
            self.connection.send("SendMessage", payload)
            print(f"✅ Вердикт '{verdict}' отправлен.")
        except Exception as e:
            self._logger.error(f"Ошибка при отправке вердикта: {e}")

    async def input_loop(self):
        """Асинхронный цикл для обработки пользовательского ввода без блокировки."""
        loop = asyncio.get_event_loop()
        while True:
            verdict = await loop.run_in_executor(None, sys.stdin.readline)
            self.send_verdict(verdict.strip())

    async def run(self):
        setup_logging()
        self._logger.info(f"Имя бота: {self.user_name}")

        # --- ДАННЫЕ ДЛЯ ВХОДА В ИГРУ ---
        # ВАЖНО: Используйте URL игры старого формата, например: https://sigame.vladimirkhil.com/?_b199742
        game_url = "https://sigame.vladimirkhil.com/?_b199742"  # <--- ВСТАВЬТЕ ВАШ URL СЮДА
        password = "1212"  # <--- ВСТАВЬТЕ ВАШ ПАРОЛЬ СЮДА (или оставьте пустым: "")

        match = re.search(r'_\w?(\d+)', game_url)
        if not match:
            self._logger.error(f"Не удалось извлечь ID из URL: {game_url}. Убедитесь, что URL имеет формат '?_bXXXXXX'.")
            return

        game_id = int(match.group(1))
        self._logger.info(f"ID игры: {game_id}")

        host_hub_url = f"{BASE_SERVER_URI}/sihost"
        self._logger.info(f"Подключение к хабу: {host_hub_url}")

        self.connection = HubConnectionBuilder() \
            .with_url(host_hub_url, options={"headers": {"x-requested-with": "XMLHttpRequest"}}) \
            .with_hub_protocol(MessagePackHubProtocol()) \
            .build()

        self.connection.on_open(self.on_open)
        self.connection.on_error(self.handle_error)
        self.connection.on("Receive", self.on_receive)

        try:
            self.connection.start()
            await asyncio.wait_for(self.connection_opened.wait(), timeout=10)

            if self.connection_error:
                raise ConnectionError(f"Не удалось установить соединение: {self.connection_error}")

            join_payload = {"GameId": game_id, "UserName": self.user_name, "Role": PLAYER_ROLE, "Sex": PLAYER_SEX, "Password": password or None, "Pin": None}
            self._logger.info(f"Отправка запроса на присоединение к игре в роли '{PLAYER_ROLE}'...")
            self.connection.send("JoinGame", [join_payload], self.on_join_game_result)

            await asyncio.wait_for(self.game_joined.wait(), timeout=15)

            if not self.join_success:
                self._logger.warning("Бот не смог присоединиться к игре и завершает работу.")
                return

            self._logger.info("Бот в игре в роли ведущего. Ожидание ответов игроков...")

            input_task = asyncio.create_task(self.input_loop())
            await input_task

        except asyncio.TimeoutError:
            self._logger.error("Тайм-аут операции. Сервер не ответил вовремя.")
        except Exception as e:
            self._logger.error(f"Произошла критическая ошибка: {e}")
        finally:
            if self.connection and self.connection.transport:
                 self.connection.stop()
                 self._logger.info("Работа бота завершена.")


async def main():
    print("--- Консольный клиент SIGame (Ведущий) ---")
    await SIGameBot().run()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nРабота прервана пользователем.")
