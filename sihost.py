
import requests
import json
import logging
import time
import threading
from signalrcore.hub_connection_builder import HubConnectionBuilder

# --- Configuration ---
SERVER_DISCOVERY_URI = "https://vladimirkhil.com/api/si/servers"
USER_NAME = "JulesTheNegotiator"

# --- Global State ---
game_id = None
game_created_event = threading.Event()
game_started_event = threading.Event()

def configure_logging():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def get_server_info():
    try:
        response = requests.get(f"{SERVER_DISCOVERY_URI}?r={time.time()}", timeout=15)
        response.raise_for_status()
        server_info = response.json()[0]
        logging.info(f"Discovered Server: {server_info['uri']}")
        return server_info
    except Exception as e:
        logging.error(f"Could not get server info: {e}")
        return None

def manual_negotiate(session, hub_url):
    """Performs SignalR negotiation manually to get a connectionId."""
    negotiate_url = hub_url.replace("wss://", "https://").replace("ws://", "http://") + "/negotiate"
    try:
        logging.info(f"Manually negotiating with {negotiate_url}...")
        response = session.post(negotiate_url, timeout=15)
        response.raise_for_status()
        data = response.json()
        conn_id = data.get("connectionId")
        if not conn_id:
            raise ValueError("Negotiation response did not contain a connectionId.")
        logging.info(f"Negotiation successful. Connection ID: {conn_id}")
        return conn_id
    except Exception as e:
        logging.error(f"Manual negotiation failed: {e}")
        return None

def create_game_and_get_id(server_uri):
    """Connects to 'sionline' hub via manual negotiation to create a game."""
    session = requests.Session()
    sionline_url_base = f"{server_uri.replace('https', 'wss')}/sionline"

    connection_id = manual_negotiate(session, sionline_url_base)
    if not connection_id: return None

    connection_url = f"{sionline_url_base}?id={connection_id}"
    connection = HubConnectionBuilder()\
        .with_url(connection_url, options={"skip_negotiation": True})\
        .build()

    connection.on("GameCreated", lambda p: (
        logging.info(f"EVENT 'GameCreated': {p}"),
        globals().update(game_id=p[0]['gameID']),
        game_created_event.set()
    ))
    connection.on_error(lambda data: logging.error(f"SIONLINE Error: {data.error if hasattr(data, 'error') else data}"))

    try:
        connection.start()
        time.sleep(2)
        logging.info("SIONLINE hub connected. Sending 'CreateAndJoinGameNew'...")
        game_settings = { "networkGameName": f"{USER_NAME}'s Game", "humanPlayerName": USER_NAME, "isPrivate": False, "appSettings": { "culture": "ru-RU" } }
        connection.send("CreateAndJoinGameNew", [game_settings, "https://vladimirkhil.com/Content/Packs/Random.siq", [], True])

        if not game_created_event.wait(timeout=30):
            logging.error("Timed out waiting for game creation.")
            return None
    finally:
        connection.stop()
        logging.info("SIONLINE hub disconnected.")
    return game_id

def run_game_host(server_uri, game_id_to_join):
    """Connects to 'sihost', joins as host, starts the game, and logs everything."""
    session = requests.Session()
    sihost_url_base = f"{server_uri.replace('https', 'wss')}/sihost"

    connection_id = manual_negotiate(session, sihost_url_base)
    if not connection_id: return

    connection_url = f"{sihost_url_base}?id={connection_id}"
    connection = HubConnectionBuilder()\
        .with_url(connection_url, options={"skip_negotiation": True})\
        .build()

    connection.on("Receive", lambda p: (
        logging.info(f"IN-GAME DATA: {p}"),
        game_started_event.set() if not game_started_event.is_set() else None
    ))
    connection.on_error(lambda data: logging.error(f"SIHOST Error: {data.error if hasattr(data, 'error') else data}"))

    try:
        connection.start()
        time.sleep(2)
        logging.info("SIHOST hub connected. Joining game as host...")
        connection.send("JoinGame", [{"gameId": game_id_to_join, "personName": USER_NAME, "isHost": True, "password": None}])

        time.sleep(3)
        logging.info("Sending 'SendMessage' with 'START'...")
        connection.send("SendMessage", ["START"])

        if not game_started_event.wait(timeout=30):
            logging.error("Timed out waiting for the game to start.")
            return

        logging.info("Game has started! Now logging all events. Press Ctrl+C to exit.")
        while True: time.sleep(1)
    except KeyboardInterrupt:
        logging.info("User interrupted.")
    finally:
        connection.stop()
        logging.info("SIHOST hub disconnected.")

def main():
    configure_logging()
    server_info = get_server_info()
    if not server_info: return

    new_game_id = create_game_and_get_id(server_info['uri'])

    if new_game_id:
        run_game_host(server_info['uri'], new_game_id)
    else:
        logging.error("Failed to create game. Halting.")

if __name__ == "__main__":
    main()
