import json
import asyncio
import traceback
import uuid
import os
import aiohttp

from collections import Counter
from datetime import datetime
from pathlib import Path
import Pure.shared.sharedVariables as sv

from Pure.multiAgent_version.Agent_with_history import Agent,check_ollama_model, quit_ollama
from prompts import *
from solve_question import handle_research
from Pure.questions.question_bank import load_questions
from metric_collection_distr import metrics_logger


async def handle_distributed_calculations(question,research,max_wait_seconds=1800):

    run_id = str(uuid.uuid4())
    timeout = aiohttp.ClientTimeout(total=60)

    try:

        start_time = asyncio.get_running_loop().time()
        worker_ids = []

        while True:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{sv.FASTAPI_URL}/workers") as response:
                    response.raise_for_status()
                    data = await response.json()

            worker_ids = sorted(set(data["workers"]))

            if len(worker_ids) >= 2:
                break

            elapsed = asyncio.get_running_loop().time() - start_time

            if elapsed > max_wait_seconds:
                raise TimeoutError("At least 2 workers must connect before an experiment can start")

            print(f"Waiting for workers: {len(worker_ids)} connected, {2 - len(worker_ids)} more required")
            await asyncio.sleep(2)

        expected_workers = len(worker_ids)

        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{sv.FASTAPI_URL}/experiments",
                json={
                    "run_id": run_id,
                    "question": question,
                    "research": research,
                    "expected_workers": expected_workers,
                    "worker_ids": worker_ids
                }
            ) as response:
                response.raise_for_status()

        print(f"Created distributed experiment: {run_id} with workers {worker_ids}")

        start_time = asyncio.get_running_loop().time()

        while True:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{sv.FASTAPI_URL}/experiments/{run_id}/results") as response:
                    response.raise_for_status()
                    data = await response.json()

            results = data["results"]
            failures = data["failures"]
            expected_workers = data["expected_workers"]

            failed_workers = len(failures)
            completed_workers = len(results) + failed_workers

            if failed_workers >= expected_workers:
                raise RuntimeError(f"All workers failed for experiment {run_id}. Failures: {failures}")

            if completed_workers >= expected_workers:

                final_results = [
                    results[str(worker_id)]
                    for worker_id in worker_ids
                    if str(worker_id) in results
                ]

                if not final_results:
                    raise RuntimeError(f"No successful worker results for experiment {run_id}")

                break

            elapsed = asyncio.get_running_loop().time() - start_time

            if elapsed > max_wait_seconds:
                raise TimeoutError(f"Workers did not finish experiment {run_id}")

            print(
                f"Waiting for workers: "
                f"{len(results)} successful, "
                f"{failed_workers} failed, "
                f"{expected_workers - completed_workers} remaining"
            )

            await asyncio.sleep(1)

        # MAJORITY VOTING USING SUCCESSFUL WORKERS ONLY
        vote_counts = Counter(final_results)
        majority_answer, majority_votes = vote_counts.most_common(1)[0]
        active_workers = len(final_results)
        required_majority = (active_workers // 2) + 1

        if majority_votes >= required_majority:
            return majority_answer

        return "#not_good"

    finally:
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.delete(f"{sv.FASTAPI_URL}/experiments/{run_id}") as response:
                    if response.status not in (200, 404):
                        response.raise_for_status()

        except Exception as cleanup_error:
            print(f"Could not clean up experiment {run_id}: {cleanup_error}")


def verify_answer(generated_answer, question_data):
    if not generated_answer or generated_answer == "#not_good":
        return False

    gen_ans = str(generated_answer).strip().lower()
    correct_ans = str(question_data.get("correct_answer", "")).strip().lower()

    if gen_ans == correct_ans:
        return True

    acceptable_answers = question_data.get( "acceptable_answers",[])

    for ans in acceptable_answers:
        if gen_ans == str(ans).strip().lower():
            return True

    return False


async def process_question_bank(input_file: str, output_file: str,metrics_file: str):
    check_ollama_model(sv.MODEL)

    metrics_data = []
    stop_metrics_event = asyncio.Event()

    metrics_path = Path(metrics_file)
    metrics_path.parent.mkdir(parents=True,exist_ok=True)

    logger_task = asyncio.create_task(
        metrics_logger(
            1.0,
            metrics_data,
            stop_metrics_event,
            include_ollama=True,
            include_gpu=True,
            output_file=metrics_path
        )
    )

    Path(output_file).parent.mkdir( parents=True,exist_ok=True)

    try:
        agent_researcher = Agent(model=sv.MODEL,role=ROLE_RESEARCHER)
        questions = load_questions(input_file)

        if not questions:
            print("No questions found")
            return

        results_data = []

        for idx, q in enumerate(questions):
            question_text = q.get("question")

            print(f"Calculating question: " f"{idx + 1}/{len(questions)} ---")

            try:
                research = await handle_research(agent=agent_researcher,user_input=question_text,temperature=0.15, max_tokens=2000)
                answer = await handle_distributed_calculations(question=question_text,research=research)

                is_correct = verify_answer(answer, q)

                results_data.append({
                    "id": idx + 1,
                    "question": question_text,
                    "generated_answer": answer,
                    "is_correct": is_correct,
                    "expected_answers": q.get(
                        "acceptable_answers",
                        []
                    ),
                    "timestamp": datetime.now().isoformat()
                })

            except Exception as e:
                error_details = { # just trying to put 'e' in results json usually results in only empty string
                    "exception_type": type(e).__name__,
                    "message": str(e) or repr(e),
                    "traceback": traceback.format_exc()
                }

                #print(f"\nERROR processing question {idx + 1}")

                print(f"ERROR processing question {idx + 1}: {type(e).__name__}: {e}")
                traceback.print_exc()

                results_data.append({
                    "id": idx + 1,
                    "question": question_text,
                    "error": error_details,
                    "timestamp": datetime.now().isoformat()
                })

            with open(output_file, "w", encoding="utf-8") as out_f:
                json.dump(results_data, out_f, indent=4,ensure_ascii=False)

    finally:
        stop_metrics_event.set()
        await logger_task

        print("\nMetric sample counts:")
        print(f"Main: {len(metrics_data)}")
        print(f"Main metrics saved to: {metrics_path}")

        quit_ollama(sv.MODEL)


if __name__ == "__main__":
    BASE_DIR = Path(__file__).resolve().parent

    input_bank = (BASE_DIR.parent / "questions"  / sv.QUESTION_DIRECTORY  / f"{sv.DATASET}_abridged.json" )

    output_results = ( BASE_DIR / "Results" / sv.MODEL_NAME_ONLY / sv.COMPUTER / sv.DATASET / f"{sv.DATASET}_results.json")
    output_metrics = ( BASE_DIR / "Results"  / sv.MODEL_NAME_ONLY / sv.COMPUTER / sv.DATASET / f"{sv.DATASET}_main_metrics.json")

    asyncio.run(process_question_bank( str(input_bank),str(output_results),str(output_metrics)))

# TODO: MAIN CANNOT FAIL ON INVALID FORMAT!!!!!!!!!!!! (idk if that was the issue but also.... it's hard to recreate to check)

# todo: figure out what this "Process finished with exit code -1073741819 (0xC0000005)" actually is and how to fix it

# todo: make it so that when a worker completely crashed main doesnt wait for it but also crashes (to not waste time running a bad experiment)

# TODO: MAKE SURE MAIN HANDLES WORKER FAILURES CORRECTLY COUSE IT SEEMS TO NOT LOG THE FAILED ONES (IDK IF IT ACTUALLY HANDLES THEM REGARDLESS THO)