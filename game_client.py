import asyncio
import logging
import signal
import sys
import requests
from signalrcore_async.hub_connection_builder import HubConnectionBuilder

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Hardcoded server URL to bypass unreliable discovery
SERVER_API_BASE = "https://vladimirkhil.com/sigameserver-0/api/v1"

# Shared state
game_id = None
game_host_uri = None
shutdown_event = asyncio.Event()

async def create_game():
    """Creates a game and captures its ID and unique host URI."""
    global game_id, game_host_uri
    if not SERVER_API_BASE:
        logging.error("Server API base URL is not set.")
        return

    hub_url = f"{SERVER_API_BASE}/sionline"
    connection = HubConnectionBuilder().with_url(hub_url).build()
    game_created_event = asyncio.Event()
    http_post_success = False

    def on_game_created(data):
        nonlocal game_created_event
        global game_id, game_host_uri
        try:
            if http_post_success:
                game_id = data[0]['gameID']
                game_host_uri = data[0]['hostUri']
                logging.info(f"SignalR captured game {game_id} on host {game_host_uri}")
                game_created_event.set()
        except (IndexError, KeyError, TypeError):
            pass

    connection.on("GameCreated", on_game_created)
    connection.on("GameChanged", lambda data: None)
    connection.on("GameDeleted", lambda data: None)

    try:
        await connection.start()
        logging.info(f"SignalR listener started on {hub_url}. Creating auto-game...")

        auto_game_payload = { "culture": "ru-RU" }
        # Use the "double api path" that is known to work
        response = requests.post(f"https://vladimirkhil.com/sigameserver-0/api/v1/api/v1/games/auto", json=auto_game_payload, headers={'Content-Type': 'application/json'})
        response.raise_for_status()

        http_post_success = True
        logging.info(f"HTTP POST successful. Waiting for SignalR event...")
        await asyncio.wait_for(game_created_event.wait(), timeout=15)

    except requests.RequestException as e:
        logging.error(f"HTTP auto-game creation failed: {e.response.text if e.response else e}")
    except asyncio.TimeoutError:
        logging.error("Timeout: Did not receive GameCreated event.")
    except Exception as e:
        logging.error(f"An error occurred during game creation: {e}")
    finally:
        await connection.stop()
        logging.info("Disconnected from sionline hub.")


async def host_game():
    """Joins the game on its specific host and logs events."""
    global game_host_uri, game_id
    if not game_id or not game_host_uri:
        logging.error("No game ID or host URI available to join.")
        return

    hub_url = f"{game_host_uri}/sihost"
    connection = HubConnectionBuilder().with_url(hub_url).build()

    def create_event_handler(event_name):
        def handler(*args):
            logging.info(f"Received event '{event_name}': {args}")
        return handler

    event_names = ["Stage", "Round", "Theme", "Question", "Answer", "RightAnswer", "WrongAnswer", "NoAnswer", "PlayerState", "Players", "Sums", "Media", "Atom", "Resume", "Pause", "Ready", "Disconnect"]
    for event in event_names:
        connection.on(event, create_event_handler(event))

    try:
        await connection.start()
        logging.info(f"Connected to {hub_url}. Joining game {game_id}...")

        join_game_payload = { "GameId": game_id, "UserName": "Player1", "Role": 1, "Sex": 0, "Password": "" }
        join_result = await connection.invoke("JoinGame", [join_game_payload])

        if not join_result or not join_result.get("IsSuccess"):
            logging.error(f"Failed to join game: {join_result.get('ErrorType')} - {join_result.get('Message')}")
            return

        logging.info("Joined game as host. Sending START.")

        start_message = { "Text": "START", "IsSystem": True, "Sender": "Showman", "Receiver": "@" }
        await connection.invoke("SendMessage", [start_message])

        logging.info("Game started. Listening for events...")
        await shutdown_event.wait()
    except Exception as e:
        logging.error(f"An error occurred during game hosting: {e}")
    finally:
        await connection.stop()
        logging.info("Disconnected from sihost hub.")


def signal_handler(signum, frame):
    logging.info("Shutdown signal received.")
    shutdown_event.set()

async def main():
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    await create_game()
    if game_id:
        await host_game()
    else:
        logging.error("Failed to create game, cannot proceed.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    logging.info("Program exited.")
