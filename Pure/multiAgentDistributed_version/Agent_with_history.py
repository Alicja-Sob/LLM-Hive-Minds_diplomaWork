import subprocess
import time

import requests
import aiohttp
import os

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_CHAT_URL = f"{OLLAMA_HOST}/api/chat"

OLLAMA_TIMEOUT = 900

print(f"LOADED AGENT MODULE: {__file__}")
print(f"OLLAMA TIMEOUT: {OLLAMA_TIMEOUT}")

def check_ollama_model(model: str):
    """Ensure an Ollama model is available locally; pull if missing"""
    try:
        result = subprocess.run(["ollama", "list"],capture_output=True,text=True,check=True)
        if model in result.stdout:
            return
        else:
            subprocess.run(["ollama", "pull", model], check=True)
    except subprocess.CalledProcessError as e:
        print(f"Error while checking or pulling model '{model}':\n{e}")
        raise


def quit_ollama(model: str):
    """Quit Ollama. Saves a lot of RAM"""
    try:
        subprocess.run(["ollama", "stop", model])
    except Exception as e:
        print(e)


class Agent():
    def __init__(self, model, role):
        self.model = model
        self.role = role
        self.history = [{"role": "system", "content": self.role}]

    def append_user_message(self, user_input):
        self.history.append({"role": "user", "content": user_input})

    def append_assistant_message(self, response):
        self.history.append({"role": "assistant", "content": response})

    def clear_history(self):
        self.history = [{"role": "system", "content": self.role}]

    import time
    import asyncio

    async def ollama_chat(self, temperature: float = 0.7, max_tokens: int = 2000):
        package = {
            "model": self.model,
            "messages": self.history,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "no_cache": True,
            },
            "stream": False,
            "format": "json"
        }

        timeout = aiohttp.ClientTimeout(
            total=OLLAMA_TIMEOUT,
            connect=30,
            sock_connect=30,
            sock_read=OLLAMA_TIMEOUT
        )

        start = time.perf_counter()

        print(f"[Ollama] Worker request started. Model: {self.model}, timeout: {OLLAMA_TIMEOUT}s")

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(OLLAMA_CHAT_URL, json=package) as response:
                    response.raise_for_status()
                    data = await response.json()

                    elapsed = time.perf_counter() - start
                    print(f"[Ollama] Response received after {elapsed:.2f}s")

                    return data["message"]["content"]

        except Exception as e:
            elapsed = time.perf_counter() - start
            print(f"[Ollama] Request failed after {elapsed:.2f}s: {type(e).__name__}: {e}")
            raise

"""
    async def ollama_chat(self, temperature: float = 0.7, max_tokens: int = 2000):
        package = {
            "model": self.model,
            "messages": self.history,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "no_cache": True,
            },
            "stream": False,
            "format": "json"
        }

        timeout = aiohttp.ClientTimeout(total=OLLAMA_TIMEOUT,connect=30,sock_connect=30,sock_read=OLLAMA_TIMEOUT)

        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(OLLAMA_CHAT_URL, json=package) as response:
                response.raise_for_status()
                data = await response.json()
                return data["message"]["content"]

"""