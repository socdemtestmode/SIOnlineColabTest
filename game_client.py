# ==========================================
# 1. УСТАНОВКА БИБЛИОТЕК
# ==========================================
# !pip install requests signalrcore websockets==10.4 msgpack nest_asyncio

# ==========================================
# 2. ИМПОРТЫ И НАСТРОЙКА ОКРУЖЕНИЯ
# ==========================================
import asyncio
import logging
import requests
import json
import sys
import nest_asyncio
import random
from difflib import SequenceMatcher
from signalrcore.hub_connection_builder import HubConnectionBuilder
from signalrcore.protocol.messagepack_protocol import MessagePackHubProtocol
import re

# Применяем патч для разрешения вложенных циклов событий в Colab
nest_asyncio.apply()

# --- Конфигурация и константы ---
PLAYER_ROLE_STR = "Showman"
PLAYER_SEX_STR = "Male"
SIMILARITY_THRESHOLD = 0.8
JOIN_CONFIRMATION_MESSAGE = "Join"
VERDICT_CORRECT = "1"
VERDICT_INCORRECT = "0"
SERVER_ROLE = {"Player": 0, "Showman": 1}
SERVER_SEX = {"Male": 0, "Female": 1}
HARDCODED_PROXY_URI = "wss://content.vladimirkhil.com:8080"


# --- Настройка логгирования ---
def setup_logging():
    log_formatter = logging.Formatter('%(asctime)s - [%(name)s] - %(levelname)s - %(message)s')
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(log_formatter)
        root_logger.addHandler(console_handler)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("signalrcore").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("SIGameBot").setLevel(logging.DEBUG)

class SIGameBot:
    def __init__(self):
        self._logger = logging.getLogger("SIGameBot")
        self.connection = None
        self.user_name = f"testcolabbot{random.randint(1, 99):02d}"
        self.pending_answer = None
        self.correct_answer = None
        self.join_confirmed = asyncio.Event()
        self.connection_error = None

    def handle_error(self, error):
        self.connection_error = error
        self._logger.error(f"Connection error occurred: {error}", exc_info=False)
        self.join_confirmed.set()

    def check_and_validate_answer(self):
        if self.pending_answer and self.correct_answer:
            similarity = SequenceMatcher(None, self.pending_answer.lower(), self.correct_answer.lower()).ratio()
            verdict = VERDICT_CORRECT if similarity >= SIMILARITY_THRESHOLD else VERDICT_INCORRECT
            self.send_action(verdict)
            self.pending_answer = None
            self.correct_answer = None

    def parse_and_display(self, data):
        try:
            if isinstance(data, list) and len(data) > 0 and 'Text' in data[0]:
                message_text = data[0]['Text']
                if JOIN_CONFIRMATION_MESSAGE in message_text:
                    self._logger.info("Join confirmation message received.")
                    self.join_confirmed.set()

                parts = message_text.split('\n')
                command, *args = parts

                if command == "REPLIC" and len(args) > 1:
                    print(f"\n🎮 [GAME] {args[0]} говорит: {args[1]}\n")
                elif command == "ATOM" and "Type=Answer" in message_text:
                    for part in parts:
                        if part.startswith("Text="):
                            self.pending_answer = part.split('=', 1)[1]
                            print(f"\n🎮 [GAME] Ответ игрока: {self.pending_answer}\n")
                            self.check_and_validate_answer()
                            break
                elif command == "RIGHTANSWER":
                    self.correct_answer = args[0]
                    print(f"\n🎮 [GAME] Правильный ответ: {self.correct_answer}\n")
                    self.check_and_validate_answer()
        except Exception as e:
            self._logger.error(f"Error parsing received data: {e}", exc_info=True)

    def send_action(self, action):
        payload = [{"Text": action, "IsSystem": True, "Sender": self.user_name, "Receiver": "@"}]
        try:
            self.connection.send("SendMessage", payload)
        except Exception as e:
            self._logger.error(f"Error sending action '{action}': {e}")

    async def run(self):
        self._logger.info(f"Bot name: {self.user_name}")

        game_url = "https://sigame.vladimirkhil.com/?_b199742"
        password = "1212"

        game_id_str = re.search(r'_\w?(\d+)', game_url)
        if not game_id_str:
            self._logger.error(f"Неверный URL игры: {game_url}.")
            return

        game_id = int(game_id_str.group(1))
        self._logger.info(f"Подключение к игре с ID: {game_id}")

        proxy_uri = HARDCODED_PROXY_URI
        self._logger.info(f"Using hardcoded Proxy URI: {proxy_uri}")

        host_hub_url = f"{proxy_uri}/sihost"
        self.connection = HubConnectionBuilder() \
            .with_url(host_hub_url, options={"headers": {"x-requested-with": "XMLHttpRequest"}}) \
            .with_hub_protocol(MessagePackHubProtocol()) \
            .configure_logging(logging.INFO).build()

        self.connection.on("Receive", self.parse_and_display)
        self.connection.on_open(lambda: self._logger.info(f"Connected to {host_hub_url}"))
        self.connection.on_close(lambda: self._logger.info(f"Disconnected from {host_hub_url}"))
        self.connection.on_error(self.handle_error)

        try:
            self.connection.start()
            await asyncio.sleep(1)
            if self.connection_error: raise Exception("Connection failed.")

            role_id = SERVER_ROLE[PLAYER_ROLE_STR]
            sex_id = SERVER_SEX[PLAYER_SEX_STR]
            join_payload = [game_id, self.user_name, role_id, sex_id, password, ""]
            self._logger.debug(f"Sending JoinGame payload: {json.dumps(join_payload)}")
            self.connection.send("JoinGame", join_payload)

            await asyncio.wait_for(self.join_confirmed.wait(), timeout=10)
            if self.connection_error: raise Exception("JoinGame failed.")

            self._logger.info("Successfully joined game. Showman is ready.")
            self.send_action("ready")

            await self.fake_input_loop()

        except asyncio.TimeoutError:
            self._logger.error("Join confirmation not received. Assuming failure.")
        except Exception as e:
            self._logger.error(f"An error occurred: {e}", exc_info=False)
        finally:
            if self.connection.transport:
                self.connection.stop()
            self._logger.info("Bot finished.")

    async def fake_input_loop(self):
        while True:
            await asyncio.sleep(3600)

async def main():
    print("--- SIGame Console Client (Colab Version) ---")
    bot = SIGameBot()
    await bot.run()

if __name__ == "__main__":
    try:
        setup_logging()
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
