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

PAGE_PRINT_LIMIT = 10
def conversation_switch(harness:Harness):
    conversations = harness.get_conversations()
    conv_list = list(conversations.items())

    if not conv_list:
        print("No conversations stored.")
        return None

    start = 0
    while True:
        page = conv_list[start:start + PAGE_PRINT_LIMIT]
        print("---------- Conversation list ----------")
        for num, (conv_uuid, title) in enumerate(page, start=start + 1):
            print(f"{num}: {title}")


        shown = min(start+PAGE_PRINT_LIMIT, len(conv_list))
        user_input = input(
            f"Showing: {start + 1} of {shown}"
            "\nEnter [num] to select, 'next' for next page, 'q' to quit:\n"
        ).strip().lower()

        if user_input == "q":
            return None

        if user_input == "next":
            if start + PAGE_PRINT_LIMIT >= len(conv_list):
                print("No more conversations.")
                continue
            start += PAGE_PRINT_LIMIT
            continue

        if not user_input.isdigit() or not 1 <= int(user_input) <= len(conv_list):
            print("Invalid selection.")
            continue

        break
    selected = conv_list[int(user_input) - 1]

    for message in harness.load_conversation(selected[0]):
        print(f"\n-------- {message["msg_node"].message.role} --------")
        print(message["msg_node"].message.content.text)
        

def main():
    args = command_arguments()
    setup_logging(
        level=logging.INFO,
        logfile=LOG_PATH / "archivist.log",
    )

    if args.dev:
        log.info("Dev mode on (cleaned leftover files)")

    harness = Harness()

    while True:
        log.info("User turn")
        print("-------- User --------")
        user_input = input("User: ")

        if user_input.startswith("/"):
            if user_input.strip().lower() == "/conv_switch":
                conversation_switch(harness)
        else:
            chatting(harness, user_input)



if __name__ == "__main__":
    main()