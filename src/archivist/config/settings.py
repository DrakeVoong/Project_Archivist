import json
from pathlib import Path

# Project root
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# Data paths
DATA_PATH = PROJECT_ROOT / "data"
AGENT_PATH = DATA_PATH / "agents"
CONV_PATH = DATA_PATH / "conversations"
LOG_PATH = DATA_PATH / "logs"
CONFIG_PATH = DATA_PATH / "config.json"

class Settings:
    REQUIRED_KEYS = [
        "llama_cpp_dir",
        "llms_dir"
    ]

    def __init__(self):
        self.config = self._load_config()
        # self._validate()

        self.LLMS_DIR = Path(self.config["llms_dir"])
        self.LLAMA_CPP_DIR = Path(self.config["llama_cpp_dir"])

    def _load_config(self):
        if not CONFIG_PATH.exists():
            raise FileNotFoundError(
                f"Config file not found: {CONFIG_PATH}"
                )
        
        with open(CONFIG_PATH, "r", encoding="utf-8") as file:
            return json.load(file)
        
    # def _validate(self):
    #     missing = []

    #     for key in self.REQUIRED_KEYS:
    #         if key not in self.config:
    #             missing.append(key)

    #     if missing:
    #         raise ValueError(
    #             f"Missing config keys: {', '.join(missing)}"
            # )

    def _create_data_folders(self):
        AGENT_PATH.mkdir(parents=True, exist_ok=True)
        CONV_PATH.mkdir(parents=True, exist_ok=True)
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        
    def edit_config(self, key, value):
        if key not in self.config:
            raise KeyError(
                f"Key does not exist in config file: {key}"
            )
        
        self.config[key] = value

        with open(CONFIG_PATH, "w", encoding="utf-8") as file:
            json.dump(self.config, file, indent=4)

def resolve_path(p: str) -> Path:
    candidate = Path(p)
    if candidate.is_absolute() or candidate.anchor:
        raise ValueError(f"Path must be relative and inside the workspace: {p}")
    full = (PROJECT_ROOT / candidate).resolve()
    if not full.is_relative_to(PROJECT_ROOT):
        raise ValueError(f"Path must be relative and inside the workspace: {p}")
    return full


settings = Settings()