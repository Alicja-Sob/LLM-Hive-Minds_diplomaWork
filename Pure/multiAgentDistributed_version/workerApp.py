import asyncio
import aiohttp
import os
import traceback

from pathlib import Path

from Pure.multiAgentDistributed_version.SharedState import SharedState
from solve_question import run_distributed_worker
from Pure.multiAgent_version.Agent_with_history import check_ollama_model
from metric_collection_distr import metrics_logger

import Pure.shared.sharedVariables as sv


WORKER_ID = int(os.getenv("WORKER_ID", "0"))


async def worker_heartbeat():
    timeout = aiohttp.ClientTimeout(total=10)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        while True:
            try:
                url = f"{sv.FASTAPI_URL}/workers/{WORKER_ID}/heartbeat"

                async with session.post(url) as response:
                    response.raise_for_status()

            except Exception as e:
                print(f"[Worker {WORKER_ID}] Heartbeat error: {e}")

            await asyncio.sleep(15)


async def worker_loop():
    check_ollama_model(sv.MODEL)

    timeout = aiohttp.ClientTimeout(total=120)

    metrics_data = []

    stop_metrics_event = asyncio.Event()

    metrics_dir = Path(__file__).resolve().parent / "Results" / sv.MODEL_NAME_ONLY / sv.COMPUTER / sv.DATASET
    metrics_dir.mkdir(parents=True, exist_ok=True)
    metrics_file = metrics_dir / f"{sv.DATASET}_worker{WORKER_ID}_metrics.json"

    logger_task = asyncio.create_task(
        metrics_logger(1.0,metrics_data,stop_metrics_event,include_ollama=True,include_gpu=True,output_file=metrics_file))

    print(f"Starting distributed worker {WORKER_ID}")
    print(f"[Worker {WORKER_ID}] Metrics will be saved to: {metrics_file}")

    heartbeat_task = None

    try:
        connector = aiohttp.TCPConnector(force_close=True)

        async with aiohttp.ClientSession(timeout=timeout,connector=connector) as session:

            while True:
                try:
                    url = f"{sv.FASTAPI_URL}/workers/{WORKER_ID}/register"

                    async with session.post(url) as response:
                        response.raise_for_status()

                    break

                except Exception as e:
                    print(f"[Worker {WORKER_ID}] Registration error: {e}")
                    await asyncio.sleep(3)

            heartbeat_task = asyncio.create_task(worker_heartbeat())

            while True:
                url = f"{sv.FASTAPI_URL}/workers/{WORKER_ID}/next-task"

                try:
                    async with session.get(url) as response:
                        response.raise_for_status()
                        task = await response.json()

                except Exception as e:
                    print(f"[Worker {WORKER_ID}] Server connection error: {e}")
                    await asyncio.sleep(3)
                    continue

                if task.get("status") == "no_task":
                    continue

                run_id = task["run_id"]
                question = task["question"]
                research = task["research"]

                print(f"[Worker {WORKER_ID}] Processing experiment {run_id}")

                try:
                    result = await run_distributed_worker(worker_id=WORKER_ID,run_id=run_id,question=question,research=research,server_url=sv.FASTAPI_URL)

                    print(f"[Worker {WORKER_ID}] Final answer: {result}")

                except Exception as e:
                    error_traceback = traceback.format_exc()

                    print(f"\n{'=' * 60}")
                    print(f"WORKER {WORKER_ID} FAILED")
                    print(error_traceback)
                    print(f"{'=' * 60}")

                    try:
                        shared_state = SharedState(run_id=run_id,server_url=sv.FASTAPI_URL)

                        await shared_state.report_failure(worker_id=WORKER_ID,error=error_traceback)

                    except Exception as report_error:
                        print(f"[Worker {WORKER_ID}] Could not report failure: {report_error}")

    finally:
        if heartbeat_task:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass

        stop_metrics_event.set()
        await logger_task

        print(f"[Worker {WORKER_ID}] Collected {len(metrics_data)} metric samples.")
        print(f"[Worker {WORKER_ID}] Metrics saved to: {metrics_file}")


if __name__ == "__main__":
    try:
        asyncio.run(worker_loop())
    except KeyboardInterrupt:
        print(f"Worker {WORKER_ID} stopped.")
