import argparse
import logging
from pathlib import Path

log = logging.getLogger("archivist.interfaces.cli.cli" if __name__ == "__main__" else __name__)

from archivist.config.settings import CONV_PATH, LOG_PATH
from archivist.core.harness import Harness
from archivist.core.logger import setup_logging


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


def main():
    args = command_arguments()
    setup_logging(
        level=logging.INFO,
        logfile=LOG_PATH / "archivist.log",
    )

    if args.dev:
        log.info("Dev mode on (cleaned leftover files)")

    harness = Harness()

    conversation_uuids = harness.get_conversations()
    print("---------- Conversation list ----------")
    for i in range(len(conversation_uuids)):
        print(conversation_uuids[i])

    while True:
        log.info("User turn")
        user_input = input("User: ")


        log.info("Assistant turn")
        reasoning_received = False
        tool_call_received = False  
        tool_result_received = False
        content_received = False
        for msg in harness.send_message(user_input):
            if msg["type"] == "reasoning":
                tool_result_received = False
                if not reasoning_received:
                    print("-------- Reasoning --------")
                    reasoning_received = True

                print(msg["content"],end="",flush=True)
            elif msg["type"] == "tool_call":
                if not tool_call_received:
                    print("\n-------- Tool Calls --------")
                    tool_call_received = True

                print(f"{msg["content"]["name"]}({msg["content"]["arguments"]})",flush=True)
            elif msg["type"] == "tool_result":
                reasoning_received = False
                tool_call_received = False
                if not tool_result_received:
                    print("\n-------- Tool Results --------")
                    tool_result_received = True
                print(f"{msg["content"]["name"]} -> {msg["content"]["result"][:30]}",flush=True)
            elif msg["type"] == "response":
                if not content_received: 
                    print("\n-------- Content --------")
                    content_received = True

                print(msg["content"],end="",flush=True)
        print()



if __name__ == "__main__":
    main()