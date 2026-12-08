# variables shared in all system version
# collected in one global place to make running experiments easier
import os

#MODEL = "qwen3:1.7b"
#MODEL = "qwen3:4b"

#MODEL = "phi4-mini-reasoning" # tiny, so works best for single pc distributed run (in term of timeouts at least)
MODEL = "qwen3:8b"

MODEL_NAME_ONLY = normalized = ''.join(c for c in MODEL if c.isascii() and c.isalnum())

#QUESTION_DIRECTORY = "Mathematics"
#DATASET = "AQUARAT" # 50q
#DATASET = "MMLU_math" # 80q

QUESTION_DIRECTORY = "OtherCategories"
#DATASET = "MMLU_moralityAndPhilosophy" # 20q
DATASET = "MMLU_history" # 20q

COMPUTER = "AS_personal" # to divide the results based on who is running the program without making the file names even longer

CALCULATION_RUNS = 3

CONSOLE_LOGS = True

FASTAPI_URL = os.getenv("FASTAPI_URL", "http://localhost:8000").rstrip("/")

OLLAMA_NUM_PARALLEL = "1"
OLLAMA_MAX_LOADED_MODELS = "1"
OLLAMA_MAX_QUEUE = "64"
