import json

import aiohttp
import Pure.shared.sharedVariables as sv


class SharedState:

    def __init__(self, run_id: str, server_url: str = None):
        self.run_id = run_id
        self.server_url = (server_url or sv.FASTAPI_URL).rstrip("/")
        self.timeout = aiohttp.ClientTimeout(total=660)

    async def publish_and_wait(self, round_num: int, worker_id: int, answer: str, thought: str):

        url = (
            f"{self.server_url}/experiments/"
            f"{self.run_id}/rounds/{round_num}/publish"
        )

        payload = {
            "worker_id": worker_id,
            "answer": answer,
            "thought": thought
        }

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            print(f"\n[SharedState] SENDING TO FASTAPI")
            print(f"URL: {url}")
            print(f"Payload: {json.dumps(payload, indent=2)}")
            async with session.post(url, json=payload) as response:

                # response.raise_for_status()
                if response.status >= 400:  # DIAGNOSTIC
                    error_body = await response.text()
                    print(f"[SharedState] HTTP {response.status}: {error_body}")
                    response.raise_for_status()
                data = await response.json()

                return {
                    int(worker_id): info
                    for worker_id, info
                    in data["board"].items()
                }

    async def submit_final_result(self, worker_id: int, answer: str):

        url = (
            f"{self.server_url}/experiments/"
            f"{self.run_id}/results")

        payload = {
            "worker_id": worker_id,
            "answer": answer
        }

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(url, json=payload) as response:
                response.raise_for_status()

    async def close(self):
        pass

    async def report_failure(self, worker_id: int, error: str):
        url = f"{self.server_url}/experiments/{self.run_id}/failures"

        payload = {
            "worker_id": worker_id,
            "error": error
        }

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(url, json=payload) as response:
                response.raise_for_status()
