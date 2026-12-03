# variables shared in all system version
# collected in one global place to make running experiments easier
import os

#MODEL = "qwen3:1.7b"
MODEL = "phi4-mini-reasoning"
#MODEL = "qwen3:4b"
#MODEL = "qwen3:8b"

MODEL_NAME_ONLY = normalized = ''.join(c for c in MODEL if c.isascii() and c.isalnum())

DATASET = "MMLU_history"
QUESTION_DIRECTORY = "OtherCategories"

COMPUTER = "AS_personal" # to divide the results based on who is running the program without making the file names even longer

CALCULATION_RUNS = 3

CONSOLE_LOGS = True

FASTAPI_URL = os.getenv("FASTAPI_URL", "http://localhost:8000").rstrip("/")

OLLAMA_NUM_PARALLEL = "1"
OLLAMA_MAX_LOADED_MODELS = "1"
OLLAMA_MAX_QUEUE = "64"
