import json
import asyncio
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


async def handle_distributed_calculations(question, research, max_wait_seconds=1800):
    run_id = str(uuid.uuid4())
    timeout = aiohttp.ClientTimeout(total=60)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{sv.FASTAPI_URL}/experiments",
            json={
                "run_id": run_id,
                "question": question,
                "research": research,
                "expected_workers": sv.CALCULATION_RUNS
            }
        ) as response:
            response.raise_for_status()

    print(f"Created distributed experiment: {run_id}")

    start_time = asyncio.get_running_loop().time()

    while True:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{sv.FASTAPI_URL}/experiments/{run_id}/results") as response:
                response.raise_for_status()
                data = await response.json()

        results = data["results"]

        if len(results) == sv.CALCULATION_RUNS:
            final_results = [
                results[str(i)]
                for i in range(sv.CALCULATION_RUNS)
            ]
            break

        elapsed = asyncio.get_running_loop().time() - start_time

        if elapsed > max_wait_seconds:
            raise TimeoutError(f"Workers did not finish experiment {run_id}")

        print(f"Waiting for workers: " f"{len(results)}/{sv.CALCULATION_RUNS}")

        await asyncio.sleep(1)

    vote_counts = Counter(final_results)
    majority_answer, majority_votes = vote_counts.most_common(1)[0]

    if majority_votes >= (sv.CALCULATION_RUNS // 2) + 1:
        final_answer = majority_answer
    else:
        final_answer = "#not_good"

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.delete(f"{sv.FASTAPI_URL}/experiments/{run_id}") as response:
            response.raise_for_status()

    return final_answer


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
                results_data.append({
                    "id": idx + 1,
                    "question": question_text,
                    "error": str(e), # todo: add a string couse the e is ususally empty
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

#todo: move these to shared?
    input_bank = (BASE_DIR.parent / "questions"  / sv.QUESTION_DIRECTORY  / f"{sv.DATASET}_abridged.json" )

    output_results = ( BASE_DIR / "Results" / sv.COMPUTER / f"{sv.DATASET}_results_multiagent.json")
    output_metrics = (BASE_DIR / "metrics" / "main_metrics.json")

    asyncio.run(process_question_bank( str(input_bank),str(output_results),str(output_metrics)))


# TODO: INSTEAD OF FOLDERS PER COMPUTER ADD COMPUTER IP OR SMTH TO THE JSON
# TODO: DATASET FOLDER FOR ALL METRICS
# computer -> dataset -> all files (metrics_... and results_ names)
# TODO: ACTUALLY MAKE SURE THIS WOKRS
# TODO: ERRORS MUST BE CLEAR ABOUT SHOWING WHERE THEY HAPPENED!!!!!!! IN STR NOT JUST EXCEPTION!!!!
# TODO: FAILED EXPERIMENT LOGS "ERROR" IN JSON AND MOVES ON!!!!!!!

# todo: add in readme on how to run the dirst version (+ update the models)
# todo: add concise (drop down) list on how many questions each databank has