# ==========================================
# 1. УСТАНОВКА БИБЛИОТЕК
# ==========================================
# !pip install requests signalrcore-async websockets==10.4 msgpack nest_asyncio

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
PLAYER_ROLE = "Player"
PLAYER_SEX = "Male"
USER_NAME_PREFIX = "jules_bot_"
BASE_SERVER_URI = "wss://content.vladimirkhil.com:8080"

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

    def on_join_game_result(self, response):
        """Колбэк, вызываемый по завершении запроса JoinGame."""
        self._logger.info(f"Получен ответ от JoinGame: {response}")
        try:
            response_dict = response[0] if isinstance(response, list) and len(response) > 0 else {}
            if response_dict.get("IsSuccess", False):
                self._logger.info("УСПЕХ: Бот успешно присоединился к игре!")
                self.join_success = True
            else:
                error_type = response_dict.get('ErrorType', 'Unknown')
                self._logger.error(f"ОШИБКА: Не удалось присоединиться к игре. Причина: {error_type}")
                self.join_success = False
        except Exception as e:
            self._logger.error(f"Исключение при обработке ответа JoinGame: {e}")
        finally:
            self.game_joined.set()

    def on_receive(self, data):
        """Обработчик для всех остальных сообщений от сервера."""
        self._logger.info(f"Сообщение от сервера: {data}")


    async def run(self):
        setup_logging()
        self._logger.info(f"Имя бота: {self.user_name}")

        game_url = input("Введите URL игры: ")
        password = input("Введите пароль от игры: ")

        match = re.search(r'_\w?(\d+)', game_url)
        if not match:
            self._logger.error(f"Не удалось извлечь ID игры из URL: {game_url}")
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
        self.connection.on("Receive", self.on_receive) # Для получения общих сообщений игры

        try:
            self.connection.start()
            await asyncio.wait_for(self.connection_opened.wait(), timeout=10)

            if self.connection_error:
                raise ConnectionError(f"Не удалось установить соединение: {self.connection_error}")

            join_payload = {"GameId": game_id, "UserName": self.user_name, "Role": PLAYER_ROLE, "Sex": PLAYER_SEX, "Password": password, "Pin": None}
            self._logger.info(f"Отправка запроса на присоединение к игре...")
            self.connection.send("JoinGame", [join_payload], self.on_join_game_result)

            await asyncio.wait_for(self.game_joined.wait(), timeout=15)

            if not self.join_success:
                self._logger.warning("Бот не смог присоединиться к игре. Проверьте правильность URL, пароля и доступность игры.")
                return

            self._logger.info("Бот в игре. Для выхода нажмите Ctrl+C.")
            while True: await asyncio.sleep(3600)

        except asyncio.TimeoutError:
            self._logger.error("Тайм-аут операции. Сервер не ответил вовремя.")
        except Exception as e:
            self._logger.error(f"Произошла критическая ошибка: {e}")
        finally:
            if self.connection and self.connection.transport:
                self.connection.stop()
            self._logger.info("Работа бота завершена.")

async def main():
    print("--- Консольный клиент SIGame ---")
    await SIGameBot().run()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nРабота прервана пользователем.")
