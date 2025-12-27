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
from concurrent.futures import ThreadPoolExecutor
from signalrcore.hub_connection_builder import HubConnectionBuilder
from signalrcore.protocol.messagepack_protocol import MessagePackHubProtocol

# Применяем патч для разрешения вложенных циклов событий в Colab
nest_asyncio.apply()

# --- Конфигурация ---
SERVER_DISCOVERY_URL = "https://vladimirkhil.com/api/si/servers"
# Для auto-игр пароль не нужен, а роль лучше ставить Player, т.к. ведущий назначается автоматом
PLAYER_ROLE = "Player"
PLAYER_SEX = "Male"
SIMILARITY_THRESHOLD = 0.8 # Порог схожести для авто-проверки ответов (для ведущего)

# --- Globals ---
pending_answer = None
correct_answer = None

# --- Настройка расширенного логгирования ---
log_formatter = logging.Formatter('%(asctime)s - [%(name)s] - %(levelname)s - %(message)s')
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO) # Устанавливаем уровень INFO для более чистого вывода

if root_logger.handlers:
    root_logger.handlers = []

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(log_formatter)
root_logger.addHandler(console_handler)

# Уменьшаем "шум" от библиотек
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("signalrcore").setLevel(logging.WARNING)
logging.getLogger("websockets").setLevel(logging.WARNING)

_logger = logging.getLogger("SIGameClient")

# ==========================================
# 3. ЛОГИКА ИГРЫ И ОТОБРАЖЕНИЯ
# ==========================================
def print_game_state(message):
    print(f"\n🎮 [GAME] {message}\n")

def parse_and_display(data, connection, user_name):
    """Парсит и отображает игровые события."""
    global pending_answer, correct_answer

    try:
        if not (isinstance(data, list) and len(data) > 0 and 'Text' in data[0]):
            return

        message_text = data[0]['Text']
        sender = data[0].get('Sender', 'System')
        is_system = data[0].get('IsSystem', False)

        if not is_system and sender != user_name:
            print(f"💬 {sender}: {message_text}")
            return

        parts = message_text.split('\n')
        command = parts[0]
        args = parts[1:]

        if command == "REPLIC" and len(args) > 1:
            player, replica = args[0], args[1]
            print_game_state(f"{player} говорит: {replica}")
        elif command == "GAME":
             print_game_state(f"--- ИГРА: {args[0]} ---")
        elif command == "ROUND":
            print_game_state(f"--- РАУНД {args[0]} ---")
        elif command == "ROUNDTHEMES":
            themes = ", ".join(args)
            print_game_state(f"Темы раунда: {themes}")
        elif command == "QUESTION":
            print_game_state(f"Вопрос: {args[0]}")
        elif command == "SUMS":
             print_game_state(f"Суммы: {args}")
        elif command == "ATOM" and "Type=Answer" in message_text:
            for part in parts:
                if part.startswith("Text="):
                    pending_answer = part[len("Text="):]
                    print_game_state(f"Ответ игрока: {pending_answer}")
                    break
        elif command == "RIGHTANSWER":
            correct_answer = args[0]
            print_game_state(f"Правильный ответ: {correct_answer}")

    except Exception as e:
        _logger.error(f"Error parsing received data: {e}", exc_info=True)

# ==========================================
# 4. ВЗАИМОДЕЙСТВИЕ (INPUT / SEND)
# ==========================================
async def input_loop(connection, user_name):
    loop = asyncio.get_event_loop()
    print("\n✅ Ввод активирован. Введите '/ready' для старта, '/exit' для выхода, или сообщение для чата.")
    while True:
        try:
            message = await loop.run_in_executor(None, input, "Ваш ввод > ")
            message = message.strip()
            if not message: continue
            if message == '/exit': break
            if message.startswith('/'): send_action(connection, message[1:], user_name)
            else: say(connection, message, user_name)
        except (EOFError, KeyboardInterrupt): break
        except Exception as e: _logger.error(f"Input error: {e}")

def say(connection, message, user_name):
    payload = [{"Text": message, "IsSystem": False, "Sender": user_name, "Receiver": "*"}]
    try: connection.send("SendMessage", payload)
    except Exception as e: _logger.error(f"Error sending chat message: {e}")

def send_action(connection, action, user_name):
    payload = [{"Text": action, "IsSystem": True, "Sender": user_name, "Receiver": "@"}]
    try: connection.send("SendMessage", payload)
    except Exception as e: _logger.error(f"Error sending action: {e}")

# ==========================================
# 5. ОСНОВНАЯ ФУНКЦИЯ
# ==========================================
async def main():
    print("--- SIGame Console Client (Colab Version) ---")

    rand_num = random.randint(1, 99)
    user_name = f"ColabPlayer{rand_num:02d}"
    _logger.info(f"Using player name: {user_name}")

    print("Поиск серверов...")
    try:
        response = requests.get(SERVER_DISCOVERY_URL)
        response.raise_for_status()
        servers = response.json()
        if not servers:
            _logger.error("No servers found.")
            return
        server_obj = servers[0]
        api_server_uri = server_obj.get("uri")
        proxy_uri = server_obj.get("proxyUri")
        _logger.info(f"Selected Server URI: {api_server_uri}, Proxy: {proxy_uri}")
        if not api_server_uri or not proxy_uri:
             _logger.error("Invalid server data.")
             return
    except Exception as e:
        _logger.error(f"Discovery failed: {e}")
        return

    # Создание автоматической игры
    try:
        create_game_url = f"{api_server_uri}/api/v1/games/auto"
        _logger.info(f"Creating auto game at {create_game_url}")

        create_response = requests.post(create_game_url, json={"culture": "ru-RU"})
        create_response.raise_for_status()

        response_data = create_response.json()
        if not response_data.get('isSuccess'):
            _logger.error(f"Game creation failed: {response_data}")
            return

        game_id = response_data.get('gameId')
        _logger.info(f"Game created successfully. ID: {game_id}")

        game_link = f"https://sigame.vladimirkhil.com/?g={game_id}"
        print(f"\n--- Game Link ---\n{game_link}\n-----------------\n")

    except Exception as e:
        _logger.error(f"Failed to create game: {e}")
        return

    # Подключение к SignalR
    sihost_hub_url = f"{proxy_uri}/sihost"
    _logger.info(f"Connecting to Hub: {sihost_hub_url}")

    sihost_connection = HubConnectionBuilder()\
        .with_url(sihost_hub_url)\
        .with_hub_protocol(MessagePackHubProtocol())\
        .configure_logging(logging.WARNING)\
        .with_automatic_reconnect({"type": "interval", "keep_alive_interval": 10, "intervals": [1, 3, 5]})\
        .build()

    sihost_connection.on("Receive", lambda data: parse_and_display(data, sihost_connection, user_name))

    try:
        sihost_connection.start()
        await asyncio.sleep(2)
        _logger.info("SignalR Connection established.")
    except Exception as e:
        _logger.error(f"SignalR Connection failed: {e}")
        return

    # Вход в игру
    try:
        _logger.info(f"Joining game {game_id} as {PLAYER_ROLE}...")
        join_payload = {"GameId": game_id, "UserName": user_name, "Role": PLAYER_ROLE, "Sex": PLAYER_SEX}

        join_future = asyncio.Future()
        def join_callback(message):
            try:
                if isinstance(message, list) and message and isinstance(message[0], dict):
                    msg_dict = message[0]
                    if not msg_dict.get("isSuccess"):
                        error_msg = msg_dict.get('message', 'No error message provided')
                        join_future.set_exception(Exception(f"Join failed: {error_msg}"))
                    else:
                        join_future.set_result(message)
                else:
                     join_future.set_result(message)
            except Exception as e:
                join_future.set_exception(e)

        sihost_connection.send("JoinGame", [join_payload], join_callback)

        await asyncio.wait_for(join_future, timeout=10)
        _logger.info("Successfully joined game.")
        await input_loop(sihost_connection, user_name)

    except Exception as e:
        _logger.error(f"Session error: {e}", exc_info=True)
    finally:
        _logger.info("Stopping connection...")
        sihost_connection.stop()
        print("Disconnected.")

# ==========================================
# 6. ЗАПУСК
# ==========================================
if __name__ == "__main__":
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            task = loop.create_task(main())
        else:
            asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
