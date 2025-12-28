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
SISTORAGE_URL = "https://vladimirkhil.com/sistorage/api/v1/packages/random"
PASSWORD = "1212"
PLAYER_ROLE_STR = "Showman" # "Player" or "Showman"
PLAYER_SEX_STR = "Male" # "Male" or "Female"
SIMILARITY_THRESHOLD = 0.8

# --- Enums (соответствуют серверным) ---
SERVER_ROLE = {"Player": 0, "Showman": 1}
SERVER_SEX = {"Male": 0, "Female": 1}

# --- Globals ---
pending_answer = None
correct_answer = None

# --- Настройка расширенного логгирования ---
def setup_logging():
    log_formatter = logging.Formatter('%(asctime)s - [%(name)s] - %(levelname)s - %(message)s')
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    if root_logger.handlers:
        root_logger.handlers = []

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(log_formatter)
    root_logger.addHandler(console_handler)

    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("signalrcore").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("SIGameClient").setLevel(logging.DEBUG)

_logger = logging.getLogger("SIGameClient")

def log_full(tag, data, level="DEBUG"):
    _logger.debug(f"[{tag}] {json.dumps(data, ensure_ascii=False, default=str)}")

# ==========================================
# 3. ЛОГИКА ИГРЫ И ОТОБРАЖЕНИЯ
# ==========================================
def print_game_state(message):
    print(f"\n🎮 [GAME] {message}\n")

def check_and_validate_answer(connection, user_name):
    """Проверяет ответ игрока и выносит вердикт (верно/неверно)."""
    global pending_answer, correct_answer
    if pending_answer and correct_answer:
        similarity = SequenceMatcher(None, pending_answer.lower(), correct_answer.lower()).ratio()
        _logger.info(f"Comparing '{pending_answer}' vs '{correct_answer}'. Similarity: {similarity:.2f}")

        if similarity >= SIMILARITY_THRESHOLD:
            print_game_state(f"Ответ '{pending_answer}' достаточно похож на '{correct_answer}'. Принимается.")
            send_action(connection, "1", user_name)
        else:
            print_game_state(f"Ответ '{pending_answer}' недостаточно похож на '{correct_answer}'. Отклоняется.")
            send_action(connection, "0", user_name)

        pending_answer = None
        correct_answer = None

def parse_and_display(data, connection, user_name):
    """Парсит и отображает игровые события, вызывает логику бота."""
    global pending_answer, correct_answer

    try:
        if not (isinstance(data, list) and len(data) > 0 and 'Text' in data[0]):
            return

        message_text = data[0]['Text']
        sender = data[0].get('Sender', 'System')

        if sender != user_name:
            log_full("RAW_RX", data)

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
        elif command == "ATOM" and "Type=Answer" in message_text:
            for part in parts:
                if part.startswith("Text="):
                    pending_answer = part[len("Text="):]
                    print_game_state(f"Ответ игрока: {pending_answer}")
                    check_and_validate_answer(connection, user_name)
                    break
        elif command == "RIGHTANSWER":
            correct_answer = args[0]
            print_game_state(f"Правильный ответ: {correct_answer}")
            check_and_validate_answer(connection, user_name)

    except Exception as e:
        _logger.error(f"Error parsing received data: {e}", exc_info=True)

async def get_random_package_uri():
    """Получает URI случайного пакета вопросов с SIStorage."""
    try:
        _logger.info("Requesting random package from SIStorage...")
        request_body = {
            "restrictionIds": [-1], "tagIds": [-1], "roundCount": 3,
            "tableThemeCount": 6, "themeListThemeCount": 4, "baseQuestionPrice": 100
        }
        response = requests.post(SISTORAGE_URL, json=request_body)
        response.raise_for_status()
        package = response.json()
        if package and 'directContentUri' in package:
            package_uri = package['directContentUri']
            _logger.info(f"Received random package URI: {package_uri}")
            return package_uri
        else:
            _logger.error("Failed to get a valid package URI from SIStorage response.")
            return None
    except Exception as e:
        _logger.error(f"Error getting random package: {e}", exc_info=True)
        return None

# ==========================================
# 4. ВЗАИМОДЕЙСТВИЕ (INPUT / SEND)
# ==========================================
async def input_loop(connection, user_name):
    loop = asyncio.get_event_loop()
    print("\n✅ Ввод активирован. Введите '/exit' для выхода, или сообщение для чата.")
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
    user_name = f"testcolabbot{rand_num:02d}"
    game_name = f"testcolab{rand_num:02d}"
    _logger.info(f"Bot name: {user_name}, Game name: {game_name}")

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
        _logger.info(f"Selected Server URI: {api_server_uri}")
        if not api_server_uri:
             _logger.error("Invalid server data.")
             return
    except Exception as e:
        _logger.error(f"Discovery failed: {e}")
        return

    package_uri = await get_random_package_uri()
    if not package_uri:
        return

    game_creation_url = f"{api_server_uri}/api/v1/games"

    time_settings = {
        "timeForChoosingQuestion": 30,"timeForThinkingOnQuestion": 5,"timeForPrintingAnswer": 10,
        "timeForGivingACat": 15,"timeForMakingStake": 15,"timeForThinkingOnSpecial": 15, "timeOfRound": 600,
        "timeForChoosingFinalTheme": 20,"timeForFinalThinking": 25,"timeForShowmanDecisions": 10,
        "timeForRightAnswer": 3,"timeForMediaDelay": 0,"timeForBlockingButton": 1,
        "partialImageTime": 1,"imageTime": 5,
    }

    server_app_settings = {
        "timeSettings": time_settings,"readingSpeed": 20,"falseStart": "Classic","hintShowman": "HintNext",
        "oral": False,"oralPlayersActions": False,"questionWithButtonPenalty": False,
        "questionForYourselfPenalty": False,"questionForYourselfFactor": 2,"questionForAllPenalty": False,
        "managed": False,"gameMode": "Classic","partialText": False,"partialImages": False,
        "playAllQuestionsInFinalRound": False,"allowEveryoneToPlayHiddenStakes": False,
        "displaySources": True,"randomQuestionsBasePrice": 100,"randomRoundsCount": 3,
        "randomThemesCount": 6,"culture": "","buttonPressMode": "FirstWins",
        "preloadRoundContent": True,"useApellations": True,"displayAnswerOptionsOneByOne": False,
        "displayAnswerOptionsLabels": False,
    }

    game_settings = {
        "humanPlayerName": user_name, "networkGameName": game_name, "networkGamePassword": PASSWORD,
        "networkVoiceChat": "", "isPrivate": False, "allowViewers": True,
        "showman": {"name": user_name, "isHuman": True, "isMale": PLAYER_SEX_STR == "Male"},
        "players": [
             {"name": " ", "isHuman": True}, {"name": " ", "isHuman": True}
        ],
        "viewers": [], "appSettings": server_app_settings
    }

    package_info = {
        "type": 1, "uri": package_uri, "contentServiceUri": None, "secret": None, "source": None,
    }

    game_creation_payload = {
        "gameSettings": game_settings, "packageInfo": package_info, "computerAccounts": []
    }

    game_id = -1
    host_uri = None
    try:
        _logger.info("Attempting to create a custom game...")
        log_full("GAME_CREATE_PAYLOAD", game_creation_payload)

        headers = {'X-Requested-With': 'XMLHttpRequest'}
        response = requests.post(game_creation_url, json=game_creation_payload, headers=headers)
        response.raise_for_status()

        result = response.json()
        game_id = result.get("gameId")
        host_uri = result.get("hostUri")

        _logger.info(f"SUCCESS! Created custom game! Game ID: {game_id}, Host URI: {host_uri}")
        print(f"\n🎉 Игра успешно создана! Ссылка для подключения: https://sigame.vladimirkhil.com/?_{game_id}\n")

    except requests.exceptions.HTTPError as e:
        _logger.error(f"Failed to create custom game. Status: {e.response.status_code}")
        try: _logger.error(f"Error details: {e.response.json()}")
        except json.JSONDecodeError: _logger.error(f"Raw error response: {e.response.text}")
        return
    except Exception as e:
        _logger.error(f"An unexpected error occurred during game creation: {e}", exc_info=True)
        return

    if not game_id or not host_uri:
        _logger.error("Could not retrieve Game ID or Host URI from creation response.")
        return

    host_hub_url = f"{host_uri}/sihost"
    _logger.info(f"Connecting to game hub: {host_hub_url}")
    connection = HubConnectionBuilder() \
        .with_url(host_hub_url, options={"headers": {"x-requested-with": "XMLHttpRequest"}}) \
        .with_hub_protocol(MessagePackHubProtocol()) \
        .configure_logging(logging.WARNING).build()

    connection.on("Receive", lambda data: parse_and_display(data, connection, user_name))
    connection.on_open(lambda: _logger.info(f"Connected to {host_hub_url}"))
    connection.on_close(lambda: _logger.info(f"Disconnected from {host_hub_url}"))
    connection.on_error(lambda e: _logger.error(f"Connection error: {e}", exc_info=True))

    try:
        connection.start()
        await asyncio.sleep(1)

        _logger.info("Connection started. Joining game...")
        role_id = SERVER_ROLE[PLAYER_ROLE_STR]
        sex_id = SERVER_SEX[PLAYER_SEX_STR]
        join_payload = [str(game_id), user_name, role_id, sex_id, PASSWORD, ""] # PIN is an empty string
        log_full("JOIN_PAYLOAD", join_payload)
        connection.send("JoinGame", join_payload)

        await asyncio.sleep(2)

        _logger.info("Showman is ready. Sending 'ready' command to start the game.")
        send_action(connection, "ready", user_name)

        input_task = asyncio.create_task(input_loop(connection, user_name))
        await input_task

    except Exception as e:
        _logger.error(f"An unexpected error occurred in the main game loop: {e}", exc_info=True)
    finally:
        if connection.transport and connection.transport.is_alive:
            connection.stop()
        _logger.info("Main function finished.")

# ==========================================
# 6. ЗАПУСК
# ==========================================
if __name__ == "__main__":
    try:
        setup_logging()
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(main())
        else:
            asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
