"""Context engine — assembles prompts and prunes when approaching token limits."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovelace.brain.memory import MemoryManager
    from lovelace.brain.soul import SoulManager
    from lovelace.db.database import Database

logger = logging.getLogger(__name__)

# Approximate token limits per model
MODEL_CONTEXT_LIMITS: dict[str, int] = {
    "mistral-large-latest": 128_000,
    "mistral-medium-latest": 128_000,
    "mistral-small-latest": 32_000,
    "claude-sonnet-4-20250514": 200_000,
    "claude-opus-4-20250514": 200_000,
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
}

# Rough chars-per-token ratio for estimation
CHARS_PER_TOKEN = 4


class ContextEngine:
    """Assembles context for the agent loop and prunes when needed.

    Pruning triggers at 40% of the model's max context window.
    This leaves room for the model's response + tool results.
    """

    prune_threshold: float = 0.40

    def __init__(self, soul: SoulManager, memory: MemoryManager, db: Database):
        self._soul = soul
        self._memory = memory
        self._db = db

    def get_model_limit(self, model: str) -> int:
        return MODEL_CONTEXT_LIMITS.get(model, 128_000)

    def estimate_tokens(self, text: str) -> int:
        """Rough token estimate from character count."""
        return max(1, len(text) // CHARS_PER_TOKEN)

    def estimate_messages_tokens(self, messages: list[dict]) -> int:
        """Estimate total tokens across all messages."""
        total = 0
        for msg in messages:
            content = msg.get("content", "")
            if content:
                total += self.estimate_tokens(content)
            # Tool calls add tokens too
            if msg.get("tool_calls"):
                total += self.estimate_tokens(str(msg["tool_calls"]))
        return total

    async def assemble(
        self,
        task_id: str,
        task_messages: list[dict],
        model: str,
    ) -> list[dict]:
        """Build the full context for the agent loop.

        Order:
        1. System prompt (soul + rules)
        2. Long-term memory (if any)
        3. Recent episodic memories (if relevant)
        4. Task messages (pruned if needed)
        """
        system_prompt = self._soul.get_system_prompt()

        # Add long-term memory to system prompt
        long_term = await self._memory.get_long_term()
        if long_term:
            system_prompt += f"\n\n---\n\n# Long-term Memory\n{long_term}"

        # Add recent episodes summary
        episodes = await self._memory.get_recent_episodes(limit=5)
        if episodes:
            episode_text = "\n".join(
                f"- {ep['summary'][:150]}" for ep in episodes
            )
            system_prompt += f"\n\n---\n\n# Recent Task History\n{episode_text}"

        # Maybe prune task messages
        pruned_messages = await self.maybe_prune(task_messages, model, system_prompt)

        # Assemble final context
        result = [{"role": "system", "content": system_prompt}]
        result.extend(pruned_messages)
        return result

    async def maybe_prune(
        self,
        messages: list[dict],
        model: str,
        system_prompt: str = "",
    ) -> list[dict]:
        """If total tokens exceed 40% of model max, summarize older messages."""
        max_tokens = self.get_model_limit(model)
        threshold = int(max_tokens * self.prune_threshold)

        system_tokens = self.estimate_tokens(system_prompt) if system_prompt else 0
        message_tokens = self.estimate_messages_tokens(messages)
        total = system_tokens + message_tokens

        if total <= threshold:
            return messages

        logger.info(
            f"Context pruning triggered: {total} tokens > {threshold} threshold "
            f"(model {model}, max {max_tokens})"
        )

        # Strategy: keep the last N messages that fit within threshold,
        # and prepend a summary of the older ones.
        # Reserve space: system prompt + summary + some buffer
        available = threshold - system_tokens - 500  # 500 token buffer for summary

        # Walk backwards from most recent, accumulating tokens
        kept_messages = []
        kept_tokens = 0
        for msg in reversed(messages):
            msg_tokens = self.estimate_tokens(msg.get("content", "") or "")
            if msg.get("tool_calls"):
                msg_tokens += self.estimate_tokens(str(msg["tool_calls"]))
            if kept_tokens + msg_tokens > available:
                break
            kept_messages.insert(0, msg)
            kept_tokens += msg_tokens

        # Summarize the dropped messages
        dropped = messages[: len(messages) - len(kept_messages)]
        if dropped:
            summary = self._summarize_messages(dropped)
            summary_msg = {
                "role": "user",
                "content": f"[Context summary of {len(dropped)} earlier messages: {summary}]",
            }
            kept_messages.insert(0, summary_msg)

        logger.info(
            f"Pruned {len(dropped)} messages, kept {len(kept_messages)}, "
            f"~{kept_tokens} tokens"
        )
        return kept_messages

    def _summarize_messages(self, messages: list[dict]) -> str:
        """Create a brief text summary of messages.

        This is a simple extractive summary. A real implementation would
        use a smaller LLM (e.g., mistral-small) for abstractive summarization.
        """
        parts = []
        for msg in messages:
            role = msg.get("role", "?")
            content = msg.get("content", "")
            if content and role in ("user", "assistant"):
                # Take first 100 chars of each message
                parts.append(f"{role}: {content[:100]}")
            elif msg.get("tool_calls"):
                tool_names = []
                for tc in msg["tool_calls"]:
                    if isinstance(tc, dict):
                        fn = tc.get("function", {})
                        tool_names.append(fn.get("name", "?"))
                parts.append(f"assistant called: {', '.join(tool_names)}")

        # Limit total summary length
        summary = " | ".join(parts)
        return summary[:500]
