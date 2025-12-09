
import requests
import logging
import random
import time
import threading
from signalrcore.hub_connection_builder import HubConnectionBuilder
from urllib.parse import urlparse

SERVER_DISCOVERY_URI = "https://vladimirkhil.com/api/si/servers"
# I'll use a known good random package endpoint from your previous info
PACKAGE_URI_ENDPOINT = "https://vladimirkhil.com/sistorage/api/v1/packages/random"
USER_NAME = "Jules"

game_id = None
game_created = threading.Event()

def get_server_info(server_discovery_uri):
    """Discovers the game server's URI."""
    try:
        response = requests.get(f"{server_discovery_uri}?r={random.random()}")
        response.raise_for_status()
        servers = response.json()
        if not servers:
            raise ValueError("No servers found")
        # Assuming the first server is the correct one as per the original script
        return servers[0]
    except (requests.exceptions.RequestException, ValueError) as e:
        logging.error(f"Could not get server info: {e}")
        return None

def get_random_package_uri():
    """Fetches a random package URI from the SIStorage server."""
    try:
        response = requests.post(PACKAGE_URI_ENDPOINT, json={}, timeout=20)
        response.raise_for_status()
        package_data = response.json()
        uri = package_data.get("directContentUri")
        if uri:
            logging.info(f"Successfully fetched random package URI: {uri}")
            return uri
        else:
            logging.error(f"Random package response is missing 'directContentUri': {package_data}")
            return None
    except requests.exceptions.RequestException as e:
        logging.error(f"API request for random package failed: {e}")
        return None

def on_game_created(payload):
    """Callback for the GameCreated event."""
    global game_id
    logging.info(f"EVENT 'GameCreated': {payload}")
    # The payload is a list containing a dictionary
    game_id = payload[0]['gameID']
    game_created.set()

def on_receive(payload):
    """Callback for receiving all in-game messages."""
    logging.info(f"IN-GAME MESSAGE: {payload}")

def create_game(server_uri, package_uri, user_name):
    """Connects to the sionline hub and creates a new game."""
    parsed_uri = urlparse(server_uri)
    sionline_url = f"wss://{parsed_uri.netloc}{parsed_uri.path}/sionline"

    logging.info(f"Connecting to SIOnline hub at {sionline_url}")

    connection = HubConnectionBuilder()\
        .with_url(sionline_url)\
        .with_automatic_reconnect({
            "type": "interval", "keep_alive_interval": 10,
            "intervals": [1, 3, 5, 10]
        })\
        .build()

    connection.on("GameCreated", on_game_created)
    connection.on_error(lambda data: logging.error(f"SIONLINE Connection error: {data}"))

    try:
        connection.start()
        logging.info("Connection to sionline hub started. Creating game...")

        game_settings = {
            "humanPlayerName": user_name,
            "networkGameName": f"{user_name}'s Game",
            "networkGamePassword": "", "networkVoiceChat": "",
            "isPrivate": False, "allowViewers": True,
            "showman": {"name": user_name, "isHuman": True, "isMale": True},
            "players": [], "viewers": [],
            "appSettings": {
                "timeSettings": {"timeForChoosingQuestion": 30, "timeForThinkingOnQuestion": 60, "timeForPrintingAnswer": 60, "timeForGivingACat": 30, "timeForMakingStake": 30, "timeForThinkingOnSpecial": 60, "timeOfRound": 0, "timeForChoosingFinalTheme": 60, "timeForFinalThinking": 60, "timeForShowmanDecisions": 60, "timeForRightAnswer": 5, "timeForMediaDelay": 0, "timeForBlockingButton": 5, "partialImageTime": 0, "imageTime": 10},
                "readingSpeed": 20, "falseStart": True, "hintShowman": False,
                "gameMode": 0, "culture": "ru-RU", "buttonPressMode": 1,
            }
        }

        connection.send("CreateAndJoinGameNew", [game_settings, package_uri, [], True])

        logging.info("Waiting for game to be created...")
        if not game_created.wait(timeout=30):
             logging.error("Timed out waiting for GameCreated event.")
             return None

    finally:
        connection.stop()
        logging.info("Connection to sionline hub stopped.")

    return game_id

def join_game(server_uri, game_id, user_name):
    """Connects to the sihost hub and joins the game to log events."""
    parsed_uri = urlparse(server_uri)
    sihost_url = f"wss://{parsed_uri.netloc}{parsed_uri.path}/sihost"

    logging.info(f"Connecting to SIHost hub at {sihost_url}")

    connection = HubConnectionBuilder()\
        .with_url(sihost_url)\
        .with_automatic_reconnect({
            "type": "interval", "keep_alive_interval": 10,
            "intervals": [1, 3, 5, 10]
        })\
        .build()

    connection.on("Receive", on_receive)
    connection.on_error(lambda data: logging.error(f"SIHOST Connection error: {data}"))

    try:
        connection.start()
        logging.info("Connection to sihost hub started. Joining as host...")

        # The payload seems to be a list containing a dictionary
        connection.send("JoinGame", [{"gameId": game_id, "personName": user_name, "isHost": True, "password": ""}])

        logging.info("Successfully joined game. Now logging all events. Press Ctrl+C to exit.")
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        logging.info("User interrupted. Shutting down.")
    finally:
        connection.stop()
        logging.info("Connection to sihost hub stopped.")

def main():
    """Main function."""
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

    server_info = get_server_info(SERVER_DISCOVERY_URI)
    if not server_info:
        return

    logging.info(f"Using server: {server_info['uri']}")

    package_uri = get_random_package_uri()
    if not package_uri:
        return

    created_game_id = create_game(server_info['uri'], package_uri, USER_NAME)

    if created_game_id:
        logging.info(f"Game successfully created with ID: {created_game_id}")
        join_game(server_info['uri'], created_game_id, USER_NAME)
    else:
        logging.error("Failed to create game. Halting.")

if __name__ == "__main__":
    main()
