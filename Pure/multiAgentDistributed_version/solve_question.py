import json
from collections import Counter

import Pure.shared.sharedVariables as sv

from Pure.multiAgentDistributed_version.SharedState import SharedState
from Pure.multiAgent_version.Agent_with_history import Agent
from prompts import *


MAX_LOOPS = 3


async def run_worker_autonomous(worker_id: int, agent: Agent, start_input: str, shared_state: SharedState,
                                max_tokens: int):
    current_prompt = start_input
    have_final_answer = False

    for round_num in range(MAX_LOOPS):
        if not have_final_answer:
            agent.append_user_message(current_prompt)
            response = await agent.ollama_chat(temperature=0.1, max_tokens=max_tokens)
            if sv.CONSOLE_LOGS:
                print(f"\n{'=' * 60}")
                print(f"[Worker {worker_id}] RAW OLLAMA RESPONSE - ROUND {round_num}")
                print(response)
                print(f"{'=' * 60}\n")
            agent.append_assistant_message(response)

            try:
                data = json.loads(response)
                #my_answer = data.get("final_answer", "#error")
                my_answer = str(data.get("final_answer", "#error"))
                my_thought = data.get("thought", "")
            except json.decoder.JSONDecodeError:
                my_answer = "#invalid_format"
                my_thought = "Agent failed to produce valid JSON"

            if sv.CONSOLE_LOGS:
                print(f"[Worker {worker_id}] PARSED OUTPUT - ROUND {round_num}")
                print(f"Answer: {my_answer!r} (type: {type(my_answer).__name__})")
                print(f"Thought: {my_thought}")

        board = await shared_state.publish_and_wait(round_num, worker_id, my_answer, my_thought)
        all_answers = [info["answer"] for info in board.values()]

        active_workers = len(board)
        if active_workers == 0:
            raise RuntimeError("No active workers remain")

        vote_counts = Counter(all_answers)
        majority_answer, majority_votes = vote_counts.most_common(1)[0]
        required_majority = (active_workers // 2) + 1

        if majority_votes >= required_majority and my_answer == majority_answer and not have_final_answer:
            if sv.CONSOLE_LOGS:
                print(f"[Worker {worker_id}] I agree with majority ({my_answer}). End of work.")
            have_final_answer = True

        if majority_votes == active_workers:
            return my_answer

        if round_num < MAX_LOOPS - 1 and not have_final_answer:
            if sv.CONSOLE_LOGS:
                print(f"[Worker {worker_id}] {my_answer}, Majority: {majority_answer}. Recalculating answer.")

            other_thoughts = []
            for w_id, info in board.items():
                if w_id != worker_id:
                    other_thoughts.append(f"Worker {w_id} (Answer: {info['answer']}): {info['thought']}")

            thoughts_text = "\n".join(other_thoughts)
            current_prompt = (
                f"Your answer ({my_answer}) is different from other agents. "
                f"The majority answer is: {majority_answer}.\n"
                f"Here is how they came up with their answers:\n{thoughts_text}\n\n"
                f"Please analyze your previous thought process step by step. Look for arithmetic or logical mistakes. Calculate again carefully. "
                f"If you found a mistake, provide the new result. If you are absolutely certain your previous result was correct, provide it again. Return ONLY a valid JSON with 'thought' and 'final_answer' keys. "
            )

    return my_answer


async def handle_research(agent: Agent, user_input, temperature: float, max_tokens: int):
    agent.clear_history()
    agent.append_user_message(user_input)
    raw_insight = await agent.ollama_chat(temperature=temperature, max_tokens=max_tokens)

    try:
        return json.dumps(json.loads(raw_insight), indent=2)
    except json.decoder.JSONDecodeError:
        return "#invalid_format"


async def run_distributed_worker(worker_id: int, run_id: str, question: str, research: str, server_url: str):
    shared_state = SharedState(run_id=run_id,server_url=server_url)

    role = ROLES_CALCULATOR[worker_id % len(ROLES_CALCULATOR)]
    agent = Agent(model=sv.MODEL, role=role)
    start_input = f"QUESTION: {question}\n\nRESEARCH: {research}"

    if sv.CONSOLE_LOGS:
        print(f"\n[Worker {worker_id}] INPUT")
        print(f"Question: {question}")
        print(f"Research: {research}")
        print(f"Role: {role}")
        print(f"Model: {sv.MODEL}")

    final_answer = await run_worker_autonomous(
        worker_id=worker_id,
        agent=agent,
        start_input=start_input,
        shared_state=shared_state,
        max_tokens=16000
    )

    if sv.CONSOLE_LOGS:
        print(f"\n[Worker {worker_id}] FINAL RESULT SUBMISSION")
        print(f"Final answer: {final_answer!r}")

    await shared_state.submit_final_result(worker_id, final_answer)

    if sv.CONSOLE_LOGS:
        print(f"[Worker {worker_id}] Submitted final answer: {final_answer}")

    return final_answer
