# To install the required libraries, run the following command:
# pip install requests signalrcore websockets==10.4

import asyncio
import logging
import requests
import json
from signalrcore.hub_connection_builder import HubConnectionBuilder
from signalrcore.protocol.messagepack_protocol import MessagePackHubProtocol
import sys

# --- Configuration ---
SERVER_DISCOVERY_URL = "https://vladimirkhil.com/api/si/servers"

# --- Logging ---
logging.basicConfig(level=logging.WARNING, format='%(asctime)s - %(levelname)s - %(message)s')
_logger = logging.getLogger(__name__)

# --- Game State and Display ---
def print_game_state(message):
    """Prints a formatted message to the console."""
    print(f"[GAME] {message}")

def parse_and_display(data, user_name):
    """Parses incoming data and displays it in a human-readable format."""
    try:
        if not (isinstance(data, list) and len(data) > 0 and 'Text' in data[0]):
            print_game_state(f"Received unparsed event: {json.dumps(data, indent=2)}")
            return

        message_text = data[0]['Text']
        sender = data[0].get('Sender', 'System')

        if not data[0].get('IsSystem', False) and sender != user_name:
            print_game_state(f"{sender}: {message_text}")
            return

        parts = message_text.split('\n')
        command = parts[0]
        args = parts[1:]

        if command == "REPLIC" and len(args) > 1:
            player, replica = args[0], args[1]
            print_game_state(f"{player} says: {replica}")
        elif command == "GAME":
             print_game_state(f"--- Game: {args[0]} ---")
        elif command == "ROUND":
            print_game_state(f"--- Round {args[0]} ---")
        elif command == "ROUNDTHEMES":
            themes = ", ".join(args)
            print_game_state(f"Round themes: {themes}")
        elif command == "QUESTION":
            print_game_state(f"Question: {args[0]}")
        elif command == "SHOWTABLO":
            print_game_state("--- Game Board ---")
        elif command == "PLAYER":
            print_game_state(f"Player update: {', '.join(args)}")
        else:
            print_game_state(f"Received command: {command} | Args: {args}")

    except Exception as e:
        _logger.error(f"Error parsing received data: {e}. Data: {data}")

# --- Interactive Input ---
async def input_loop(connection, user_name):
    """Handles user input and sends messages to the server."""
    loop = asyncio.get_event_loop()
    while True:
        message = await loop.run_in_executor(None, sys.stdin.readline)
        message = message.strip()
        if not message:
            continue

        if message.startswith('/'):
            send_action(connection, message[1:], user_name)
        else:
            say(connection, message, user_name)

def say(connection, message, user_name):
    """Sends a chat message to the server."""
    print(f"[YOU] {message}")
    try:
        connection.send("SendMessage", [{"Text": message, "IsSystem": False, "Sender": user_name, "Receiver": "*"}])
    except Exception as e:
        _logger.error(f"Error sending chat message: {e}")

def send_action(connection, action, user_name):
    """Sends a game action (system message) to the server."""
    print(f"[ACTION] /{action}")
    try:
        connection.send("SendMessage", [{"Text": action, "IsSystem": True, "Sender": user_name, "Receiver": "@"}])
    except Exception as e:
        _logger.error(f"Error sending action: {e}")

# --- Main Logic ---
async def main():
    """Main function to run the SIGame console client."""
    print("--- SIGame Console Client ---")
    user_name = input("Enter your name: ")

    role_choice = input("Select role (1: Player, 2: Showman) [1]: ")
    player_role = "Showman" if role_choice == "2" else "Player"

    sex_choice = input("Select sex (1: Male, 2: Female) [1]: ")
    player_sex = "Female" if sex_choice == "2" else "Male"

    print("Discovering game server...")
    try:
        response = requests.get(SERVER_DISCOVERY_URL)
        response.raise_for_status()
        servers = response.json()
        if not servers:
            print("Server discovery failed: No servers found.")
            return
        api_server_uri = servers[0].get("uri")
        proxy_uri = servers[0].get("proxyUri")
        if not api_server_uri or not proxy_uri:
             print("Server discovery failed: 'uri' or 'proxyUri' not found in response.")
             return
        print(f"Found server: {api_server_uri}")

    except requests.exceptions.RequestException as e:
        print(f"Server discovery failed: {e}")
        return

    try:
        create_game_url = f"{api_server_uri}/api/v1/games/auto"
        print("Creating a new game...")

        game_request_payload = {"culture": "en-US"}
        create_response = requests.post(create_game_url, json=game_request_payload)
        create_response.raise_for_status()
        response_data = create_response.json()

        if not response_data.get('isSuccess'):
            print(f"Game creation failed. Response: {response_data}")
            return

        game_id = response_data.get('gameId')
        if not game_id:
            print(f"Failed to get gameId from POST response. Response: {response_data}")
            return

        print(f"Game created successfully. Game ID: {game_id}")

    except requests.exceptions.RequestException as e:
        print(f"Failed to create game: {e}")
        return

    sihost_hub_url = f"{proxy_uri}/sihost"
    print(f"Connecting to game hub at {sihost_hub_url}...")

    connection_ready = asyncio.Event()
    sihost_connection = HubConnectionBuilder()\
        .with_url(sihost_hub_url)\
        .with_hub_protocol(MessagePackHubProtocol())\
        .configure_logging(logging.WARNING)\
        .with_automatic_reconnect({"type": "interval", "keep_alive_interval": 10, "intervals": [1, 3, 5, 10, 15, 30]})\
        .build()

    sihost_connection.on_open(connection_ready.set)
    sihost_connection.on("Receive", lambda data: parse_and_display(data, user_name))

    sihost_connection.start()
    await connection_ready.wait()
    print("Connected to game hub.")

    try:
        print(f"Joining game {game_id} as '{user_name}'...")
        join_payload = [{"GameId": game_id, "UserName": user_name, "Role": player_role, "Sex": player_sex}]

        join_event = asyncio.Event()
        join_response_data = {}

        def join_game_callback(message):
            if hasattr(message, 'error') and message.error:
                _logger.error(f"Error joining game: {message.error}")
            elif hasattr(message, 'result') and message.result:
                join_response_data.update(message.result)
            join_event.set()

        sihost_connection.send("JoinGame", join_payload, join_game_callback)
        await asyncio.wait_for(join_event.wait(), timeout=20)

        if not join_response_data.get("IsSuccess"):
             print(f"Failed to join game: {join_response_data.get('ErrorType')} - {join_response_data.get('Message')}")
             return

        print("\nSuccessfully joined game!")
        print("Type /ready to start the game.")
        print("Type any other text to chat.")
        print("Press Ctrl+C to exit.\n")

        input_task = asyncio.create_task(input_loop(sihost_connection, user_name))
        await input_task

    except Exception as e:
        print(f"\nAn error occurred during the game session: {e}")
    finally:
        sihost_connection.stop()
        print("\nDisconnected from game hub.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nClient stopped by user.")
