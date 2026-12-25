"""Replay a conversation and compare estimated prompt tokens for three history strategies."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo


def demo_turns():
    turns = []
    for week in range(1, 31):
        call_id = f"stats-{week}"
        sets = [{"exercise": "哑铃卧推", "set": n, "reps": 8 + week % 3, "weight_kg": 14}
                for n in range(1, 17)]
        turns.append([
            {"role": "user", "content": f"请回顾第 {week} 周的居家训练，看看下周是否要加重量。我每周有三天，每次四十五分钟。"},
            {"role": "assistant", "tool_calls": [{"id": call_id, "type": "function", "function": {
                "name": "get_training_stats", "arguments": "{}",
            }}]},
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps(sets, ensure_ascii=False)},
            {"role": "assistant", "content": (
                f"第 {week} 周完成了三次训练。哑铃卧推在计划范围内，先记录每组完成次数和剩余力竭次数。"
                "下周继续按周一、周三、周六安排。周一优先对比卧推的动作幅度和最后一组速度；周三把划船和下肢训练分开记录；"
                "周六复核本周的完成率。如果动作稳定且连续两次都达到目标次数上限，再考虑使用下一档哑铃。"
                "如果只有最后一组达标，就先维持重量。出差周用家里已有器械完成相近动作，并在日志里注明实际负重。"
            )},
        ])
    return turns


def load_turns(path):
    if path is None:
        return demo_turns()
    turns = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            turn = json.loads(line)
            if not isinstance(turn, list) or len(turn) < 2:
                raise ValueError("expected a JSON array with a user message and an assistant reply")
            for index, message in enumerate(turn):
                role = message.get("role") if isinstance(message, dict) else None
                if role not in ({"user"} if index == 0 else {"assistant", "tool"}):
                    raise ValueError(f"unexpected role in message {index + 1}")
                content = message.get("content")
                if not isinstance(content, str) and not (role == "assistant" and content is None):
                    raise ValueError(f"expected text content in message {index + 1}")
                if role == "tool" and not isinstance(message.get("tool_call_id"), str):
                    raise ValueError(f"missing tool_call_id in message {index + 1}")
                calls = message.get("tool_calls")
                if calls is not None and (role != "assistant" or not isinstance(calls, list)
                                          or any(not isinstance(call, dict) for call in calls)):
                    raise ValueError(f"invalid tool_calls in message {index + 1}")
            if turn[-1]["role"] != "assistant" or not turn[-1].get("content") or turn[-1].get("tool_calls"):
                raise ValueError("must end with a text assistant reply")
        except ValueError as exc:
            raise ValueError(f"{path}:{line_number}: {exc}") from exc
        turns.append(turn)
    if not turns:
        raise ValueError(f"{path}: no turns found")
    return turns


def reduction(before, after):
    saved = before - after
    return {"before_tokens": before, "after_tokens": after, "saved_tokens": saved,
            "reduction_pct": round(saved / before * 100, 2) if before else None}


@dataclass
class SummaryUsage:
    calls: int = 0
    failures: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0


class MeteredSummarizer:
    def __init__(self, *, live_client, offline_summary_tokens):
        self.client = live_client
        self.offline_summary = "摘" * offline_summary_tokens
        self.usage = SummaryUsage()

    async def complete_text(self, messages):
        from app.llm.tokens import estimate_tokens, message_tokens

        self.usage.calls += 1
        self.usage.prompt_tokens += sum(map(message_tokens, messages))
        try:
            result = await self.client.complete_text(messages) if self.client else self.offline_summary
        except Exception:
            self.usage.failures += 1
            raise
        if not result.strip():
            self.usage.failures += 1
        self.usage.output_tokens += estimate_tokens(result)
        return result


async def evaluate(turns, *, database_url, live_summary, sync_only):
    from app.agent.prompts import DROPPED_NOTE
    from app.config import settings
    from app.context import builder as builder_module, compressor as compressor_module
    from app.context.history import fit_recent_groups, rows_to_groups
    from app.conversation import repository
    from app.database.models import User
    from app.database.session import SessionLocal, engine, init_db
    from app.llm.tokens import message_tokens

    if str(engine.url) != database_url:
        raise RuntimeError("context evaluation requires its own temporary database")
    cfg = settings.context
    summarizer = MeteredSummarizer(live_client=compressor_module.get_llm("fast") if live_summary else None,
                                  offline_summary_tokens=cfg.summary_max_tokens)
    compressor = compressor_module.ContextCompressor()
    builder = builder_module.ContextBuilder(compressor)
    results = []
    try:
        await init_db()
        async with SessionLocal.begin() as db:
            user = User(username="eval-context", password_hash="!evaluation-disabled-login")
            db.add(user)
            await db.flush()
        session = await repository.create_session(user.id, "context evaluation")
        fixed_now = datetime(2026, 1, 1, tzinfo=timezone.utc).astimezone(ZoneInfo(settings.timezone))
        with (patch.object(compressor_module, "get_llm", return_value=summarizer),
              patch.object(builder_module, "local_now", return_value=fixed_now)):
            initial = await builder.build(session_id=session.id, user_id=user.id, user_message="")
            system = initial.messages[0]
            for index, turn in enumerate(turns):
                usage_before = asdict(summarizer.usage)
                background_compressed = False
                if index and not sync_only:
                    background_compressed = await compressor.maybe_compress(session.id)

                rows = await repository.load_messages(session.id)
                groups = rows_to_groups(rows, cfg.history_tool_result_tokens)
                kept, dropped = fit_recent_groups(groups, cfg.history_token_budget)
                budget_system = {**system, "content": system["content"] + (
                    DROPPED_NOTE.format(count=dropped) if dropped else ""
                )}
                history_tokens = sum(group.tokens for group in groups)
                current_tokens = message_tokens(turn[0])
                full = message_tokens(system) + history_tokens + current_tokens
                window = message_tokens(budget_system) + sum(group.tokens for group in kept) + current_tokens
                built = await builder.build(session_id=session.id, user_id=user.id, user_message=turn[0]["content"])
                actual = sum(map(message_tokens, built.messages))
                usage = {key: total - usage_before[key] for key, total in asdict(summarizer.usage).items()}
                results.append({
                    "turn": index + 1,
                    "full_history_prompt_tokens": full,
                    "window_only_prompt_tokens": window,
                    "compressed_prompt_tokens": actual,
                    "vs_full_history": reduction(full, actual),
                    "vs_window_only": reduction(window, actual),
                    "full_history_tokens": history_tokens,
                    "retained_history_tokens": built.stats["history_tokens"],
                    "window_only_dropped_turns": dropped,
                    "compression_dropped_turns": built.stats["dropped_turns"],
                    "has_summary": built.stats["has_summary"],
                    "background_compressed": background_compressed,
                    "sync_compressed": built.stats["compressed_now"],
                    "summary_usage": usage,
                })
                await repository.append_messages(session.id, f"turn-{index + 1}", turn)
    finally:
        await engine.dispose()

    full_total = sum(row["full_history_prompt_tokens"] for row in results)
    window_total = sum(row["window_only_prompt_tokens"] for row in results)
    compressed_total = sum(row["compressed_prompt_tokens"] for row in results)
    summary_overhead = summarizer.usage.prompt_tokens + summarizer.usage.output_tokens
    return {
        "token_count_method": "fitnesspro_estimator",
        "summary_mode": "live" if live_summary else "fixed_length_placeholder",
        "summary_model": summarizer.client.model if live_summary else None,
        "offline_summary_tokens": cfg.summary_max_tokens if not live_summary else None,
        "schedule": "synchronous_only" if sync_only else "background_completed_before_next_turn",
        "context_config": cfg.model_dump(),
        "totals": {
            "turns": len(results),
            "turns_with_summary": sum(row["has_summary"] for row in results),
            "vs_full_history": reduction(full_total, compressed_total),
            "vs_window_only": reduction(window_total, compressed_total),
            "net_vs_full_history": reduction(full_total, compressed_total + summary_overhead),
            "net_vs_window_only": reduction(window_total, compressed_total + summary_overhead),
            "summary_usage": asdict(summarizer.usage),
        },
        "turns": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Optional JSONL replay, one array of messages per turn")
    parser.add_argument("--output", type=Path, help="Write the detailed JSON report to this path")
    parser.add_argument("--live-summary", action="store_true", help="Send replay history to the configured fast model for summarization")
    parser.add_argument("--sync-only", action="store_true", help="Skip post-turn compression to exercise synchronous compression")
    args = parser.parse_args()
    try:
        turns = load_turns(args.input)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    # Import the app only after overriding DATABASE_URL so the business DB is never opened.
    with TemporaryDirectory(prefix="fitnesspro-context-") as tmp:
        database_url = f"sqlite+aiosqlite:///{Path(tmp) / 'eval.db'}"
        with patch.dict(os.environ, {"DATABASE_URL": database_url}):
            report = asyncio.run(evaluate(turns, database_url=database_url, live_summary=args.live_summary,
                                          sync_only=args.sync_only))
    report["input"] = str(args.input) if args.input else "synthetic_demo"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"summary_mode": report["summary_mode"], "totals": report["totals"],
                          "report": str(args.output)}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["totals"]["summary_usage"]["failures"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
