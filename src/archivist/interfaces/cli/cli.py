import argparse
import logging
from pathlib import Path

log = logging.getLogger("archivist.interfaces.cli.cli" if __name__ == "__main__" else __name__)

from archivist.config.settings import CONV_PATH, LOG_PATH
from archivist.core.harness import Harness
from archivist.core.logger import setup_logging

# modes - CHAT, CONV_SWITCH
mode = "CHAT"

def command_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("-d", "--dev", action="store_true", help="enable dev mode")
    args = parser.parse_args()

    if args.dev:
        files = [
            CONV_PATH / "conversations.db",
            LOG_PATH / "llama_server_log.txt",
            LOG_PATH / "archivist.log",
        ]

        for file in files:
            Path(file).unlink(missing_ok=True)

    return args

# Modes

# Chat with an agent
def chatting(harness:Harness, user_input:str):
    log.info("Assistant turn")
    reasoning_received = False
    tool_call_received = False  
    tool_result_received = False
    content_received = False
    for msg in harness.send_message(user_input):
        if msg["type"] == "reasoning":
            tool_call_received = False
            tool_result_received = False
            content_received = False
            if not reasoning_received:
                print("-------- Reasoning --------")
                reasoning_received = True

            print(msg["content"],end="",flush=True)
        elif msg["type"] == "tool_call":
            reasoning_received = False
            tool_result_received = False
            content_received = False
            if not tool_call_received:
                print("\n-------- Tool Calls --------")
                tool_call_received = True
                
            if msg["content"]["id"] and msg["content"]["index"] > 0:
                print()

            print(msg["content"]["token"],end="",flush=True)
        elif msg["type"] == "tool_result":
            reasoning_received = False
            tool_call_received = False
            content_received = False
            if not tool_result_received:
                print("\n-------- Tool Results --------")
                tool_result_received = True

            preview = msg["content"]["result"][:30].replace("\n", "\\n")
            print(f"{msg["content"]["name"]} -> {preview}",flush=True)
        elif msg["type"] == "response":
            if not content_received: 
                reasoning_received = False
                tool_call_received = False
                tool_result_received = False
                print("\n-------- Content --------")
                content_received = True

            print(msg["content"],end="",flush=True)
    print()

# Conversation list
# show user the conversation stored in db
def print_conversation_list(harness:Harness):
    conversations = harness.get_conversations()
    print("---------- Conversation list ----------")
    for conv_uuid, title in conversations.items():
        print(f"{conv_uuid}: {title}")

PAGE_PRINT_LIMIT = 10
def conversation_switch(harness:Harness):
    print("---------- Conversation list ----------")
    conversations = harness.get_conversations()

    start = 0
    while start <= len(conversations):
        batch_count = 0
        if batch_count < 10:
            for i, (conv_uuid, title) in enumerate(conversations.items()):
                print(f"{conv_uuid}: {title}")
                batch_count += 1
                start += 1

        user_input = input(f"Showing: {start} of {len(conversations)}\n Enter [num] to select conversation or next to see next page.")

        if user_input.lower() != "next":
            break



def main():
    args = command_arguments()
    setup_logging(
        level=logging.INFO,
        logfile=LOG_PATH / "archivist.log",
    )

    if args.dev:
        log.info("Dev mode on (cleaned leftover files)")

    harness = Harness()

    print_conversation_list(harness)

    while True:
        log.info("User turn")
        user_input = input("User: ")

        if user_input.startswith("/"):
            # parse commands
            continue
        else:
            chatting(harness, user_input)



if __name__ == "__main__":
    main()