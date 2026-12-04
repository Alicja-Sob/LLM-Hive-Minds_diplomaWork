import asyncio
import uvicorn
import os
import json

from pathlib import Path
from collections import defaultdict
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from metric_collection_distr import get_system_metrics

import Pure.shared.sharedVariables as sv

server_metrics_data = []

METRICS_DIR = Path(__file__).resolve().parent / "Results" / sv.MODEL_NAME_ONLY / sv.COMPUTER / sv.DATASET
METRICS_DIR.mkdir(parents=True, exist_ok=True)

SERVER_METRICS_FILE = METRICS_DIR / f"{sv.DATASET}_coordination_server_metrics.json"

stop_server_metrics_event = asyncio.Event()
server_metrics_task = None


def save_metrics_file(filename, data):
    path = METRICS_DIR / filename
    temporary_path = path.with_suffix(".tmp")

    with open(temporary_path, "w", encoding="utf-8") as f:
        json.dump(data, f,indent=4,ensure_ascii=False)

    os.replace(temporary_path, path)


async def server_metrics_logger(interval, stop_event):
    while not stop_event.is_set():
        try:
            metrics = await asyncio.to_thread(get_system_metrics,include_ollama=False, include_gpu=False)
            server_metrics_data.append(metrics)
            metrics_snapshot = list(server_metrics_data)

            await asyncio.to_thread(save_metrics_file,"coordination_server_metrics.json",metrics_snapshot)

        except Exception as e:
            print(f"Server metrics collection error: {e}")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass

    try:
        metrics_snapshot = list(server_metrics_data)
        await asyncio.to_thread(save_metrics_file,"coordination_server_metrics.json",metrics_snapshot)

    except Exception as e:
        print(f"Final server metrics save error: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global server_metrics_task

    stop_server_metrics_event.clear()
    server_metrics_task = asyncio.create_task(server_metrics_logger(1.0,stop_server_metrics_event))

    yield

    stop_server_metrics_event.set()

    if server_metrics_task:
        await server_metrics_task


app = FastAPI(lifespan=lifespan)

experiments = {}
worker_queues = {}
synchronization_conditions = {}
connected_workers = {}
worker_last_seen = {}


class ExperimentRequest(BaseModel):
    run_id: str
    question: str
    research: str
    expected_workers: int
    worker_ids: list[int]


class PublishRequest(BaseModel):
    worker_id: int
    answer: str
    thought: str


class FinalResultRequest(BaseModel):
    worker_id: int
    answer: str


class WorkerFailureRequest(BaseModel):
    worker_id: int
    error: str


@app.post("/workers/{worker_id}/register")
async def register_worker(worker_id: int):
    connected_workers[worker_id] = True
    worker_last_seen[worker_id] = asyncio.get_running_loop().time()
    worker_queues.setdefault(worker_id, asyncio.Queue())

    return {"status": "registered", "worker_id": worker_id}


@app.post("/workers/{worker_id}/heartbeat")
async def worker_heartbeat(worker_id: int):
    if worker_id not in connected_workers:
        raise HTTPException(404, "Worker is not registered")

    worker_last_seen[worker_id] = asyncio.get_running_loop().time()

    return {"status": "heartbeat_received"}


@app.get("/workers")
async def get_connected_workers():
    current_time = asyncio.get_running_loop().time()

    active_workers = [
        worker_id
        for worker_id, last_seen in worker_last_seen.items()
        if current_time - last_seen <= 45
    ]

    return {"workers": sorted(active_workers)}


@app.post("/experiments/{run_id}/failures")
async def report_worker_failure(run_id: str, request: WorkerFailureRequest):
    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    experiment = experiments[run_id]

    if request.worker_id not in experiment["worker_ids"]:
        raise HTTPException(400, "Invalid worker ID")

    condition = synchronization_conditions[run_id]

    async with condition:
        if request.worker_id in experiment["results"]:
            raise HTTPException(409, "Worker has already submitted a result")

        experiment["failures"][request.worker_id] = request.error
        condition.notify_all()

    return {"status": "failure_received"}


@app.post("/experiments")
async def create_experiment(request: ExperimentRequest):
    run_id = request.run_id

    if run_id in experiments:
        raise HTTPException(409, "Experiment already exists")

    if len(request.worker_ids) < 2:
        raise HTTPException(400, "At least 2 workers are required")

    if len(set(request.worker_ids)) != len(request.worker_ids):
        raise HTTPException(400, "Duplicate worker IDs")

    if request.expected_workers != len(request.worker_ids):
        raise HTTPException(400, "Worker count does not match worker IDs")

    for worker_id in request.worker_ids:
        if worker_id not in connected_workers:
            raise HTTPException(400, f"Worker {worker_id} is not registered")

    experiments[run_id] = {
        "question": request.question,
        "research": request.research,
        "expected_workers": request.expected_workers,
        "worker_ids": request.worker_ids,
        "boards": defaultdict(dict),
        "results": {},
        "failures": {}
    }

    synchronization_conditions[run_id] = asyncio.Condition()

    for worker_id in request.worker_ids:
        queue = worker_queues.setdefault(worker_id,asyncio.Queue())

        await queue.put({
            "run_id": run_id,
            "question": request.question,
            "research": request.research
        })

    return {
        "status": "created",
        "run_id": run_id,
        "expected_workers": request.expected_workers,
        "worker_ids": request.worker_ids
    }


@app.get("/workers/{worker_id}/next-task")
async def get_next_task(worker_id: int):
    if worker_id not in connected_workers:
        raise HTTPException(404, "Worker is not registered")

    worker_last_seen[worker_id] = asyncio.get_running_loop().time()
    queue = worker_queues.setdefault(worker_id,asyncio.Queue())

    try:
        task = await asyncio.wait_for(queue.get(), timeout=25)
        return task

    except asyncio.TimeoutError:
        return {"status": "no_task"}


@app.post("/experiments/{run_id}/rounds/{round_num}/publish")
async def publish_answer(run_id: str,round_num: int,request: PublishRequest):
    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    experiment = experiments[run_id]

    if request.worker_id not in experiment["worker_ids"]:
        raise HTTPException(400, "Invalid worker ID")

    condition = synchronization_conditions[run_id]

    async with condition:
        if request.worker_id in experiment["failures"]:
            raise HTTPException(409, "Worker has already failed")

        if request.worker_id in experiment["results"]:
            raise HTTPException(409, "Worker has already completed")

        board = experiment["boards"][round_num]

        if request.worker_id in board:
            raise HTTPException(409, "Worker has already published in this round")

        board[request.worker_id] = {
            "answer": request.answer,
            "thought": request.thought
        }

        condition.notify_all()
        await asyncio.wait_for(
            condition.wait_for(
                lambda: len(
                    set(board.keys())
                    | set(experiment["failures"].keys())
                    | set(experiment["results"].keys())
                ) >= experiment["expected_workers"]
            ),
            timeout=600
        )

        active_board = {
            worker_id: info
            for worker_id, info in board.items()
            if worker_id not in experiment["failures"]
        }

        for worker_id, answer in experiment["results"].items():
            if worker_id not in experiment["failures"] and worker_id not in active_board:
                active_board[worker_id] = {
                    "answer": answer,
                    "thought": ""
                }

        return {"board": active_board}


@app.post("/experiments/{run_id}/results")
async def submit_final_result(run_id: str,request: FinalResultRequest):

    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    experiment = experiments[run_id]

    if request.worker_id not in experiment["worker_ids"]:
        raise HTTPException(400, "Invalid worker ID")

    condition = synchronization_conditions[run_id]

    async with condition:
        if request.worker_id in experiment["failures"]:
            raise HTTPException(409, "Worker has already failed")

        if request.worker_id in experiment["results"]:
            raise HTTPException(409, "Worker has already submitted a result")

        experiment["results"][request.worker_id] = request.answer
        condition.notify_all()

    return {"status": "received"}


@app.get("/experiments/{run_id}/results")
async def get_results(run_id: str):

    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    experiment = experiments[run_id]

    return {
        "results": experiment["results"],
        "failures": experiment["failures"],
        "expected_workers": experiment["expected_workers"]
    }


@app.get("/experiments/{run_id}")
async def get_experiment(run_id: str):
    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    experiment = experiments[run_id]

    return {
        "question": experiment["question"],
        "research": experiment["research"],
        "expected_workers": experiment["expected_workers"],
        "worker_ids": experiment["worker_ids"]
    }


@app.delete("/experiments/{run_id}")
async def delete_experiment(run_id: str):
    if run_id not in experiments:
        raise HTTPException(404, "Experiment not found")

    del experiments[run_id]
    synchronization_conditions.pop(run_id, None)

    return {"status": "deleted"}


if __name__ == "__main__":
    uvicorn.run(app,host="0.0.0.0",port=8000,workers=1)
