import argparse
from pathlib import Path
import logging

log = logging.getLogger("archivist.interfaces.cli.cli" if __name__ == "__main__" else __name__)

from archivist.core.harness import Harness
from archivist.core.type import Message, Content, UserMessage, AssistantMessage, SystemMessage, ToolMessage, ToolCall
from archivist.config.settings import CONV_PATH, LOG_PATH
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

    while True:
        log.info("User turn")
        user_input = input("User: ")

        log.info("Assistant turn")
        for msg in harness.send_message(user_input):
            if isinstance(msg, AssistantMessage) and msg.content.text != "":
                print(f"{msg.name}: {msg.content.text}")
            elif isinstance(msg, ToolMessage):
                # print/format tool output
                ...


if __name__ == "__main__":
    main()