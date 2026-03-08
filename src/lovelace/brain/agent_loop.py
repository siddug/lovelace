"""Swappable agent loop — LLM reasoning + tool calling."""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol, TYPE_CHECKING

from lovelace.tools.registry import Tool, ToolRegistry

if TYPE_CHECKING:
    from lovelace.brain.guardrails import Guardrails, CircuitBreaker
    from lovelace.orchestrator.approval import ApprovalManager

logger = logging.getLogger(__name__)


@dataclass
class Turn:
    turn_number: int
    input_tokens: int
    output_tokens: int
    tool_calls: list[dict]
    duration_ms: int
    error: str | None = None


@dataclass
class AgentResult:
    task_id: str
    loop_id: str
    final_message: str
    turns: list[Turn]
    total_tokens: int
    status: str  # "completed", "budget_exhausted", "max_steps", "error", "circuit_break"


class AgentLoop(Protocol):
    """Swappable agent loop interface."""

    async def run(
        self,
        task_id: str,
        system_prompt: str,
        messages: list[dict],
        tools: ToolRegistry,
        budget_remaining: int,
        guardrails: Guardrails | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        approval_manager: ApprovalManager | None = None,
    ) -> AgentResult:
        ...


class MistralAgentLoop:
    """Agent loop using Mistral API."""

    def __init__(
        self,
        api_key: str,
        model: str = "mistral-large-latest",
        max_steps: int = 100,
        base_url: str = "",
    ):
        self.api_key = api_key
        self.model = model
        self.max_steps = max_steps
        self.base_url = base_url
        self._client: Any = None

    def _get_client(self):
        if self._client is None:
            from mistralai import Mistral

            kwargs = {"api_key": self.api_key}
            if self.base_url:
                kwargs["server_url"] = self.base_url
            self._client = Mistral(**kwargs)
        return self._client

    async def run(
        self,
        task_id: str,
        system_prompt: str,
        messages: list[dict],
        tools: ToolRegistry,
        budget_remaining: int,
        guardrails: Guardrails | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        approval_manager: ApprovalManager | None = None,
    ) -> AgentResult:
        from lovelace.brain.guardrails import GuardrailVerdict
        from lovelace.orchestrator.approval import ApprovalResult

        loop_id = str(uuid.uuid4())
        client = self._get_client()
        turns: list[Turn] = []
        total_tokens = 0
        step = 0

        # Build conversation with system prompt
        conversation: list[dict] = [{"role": "system", "content": system_prompt}]
        conversation.extend(messages)

        tool_schemas = tools.to_llm_schemas()

        while step < self.max_steps:
            step += 1
            start = time.monotonic()

            # Circuit breaker check
            if circuit_breaker and turns:
                cb_verdict = circuit_breaker.evaluate(turns)
                if cb_verdict == GuardrailVerdict.BREAK:
                    return AgentResult(
                        task_id=task_id, loop_id=loop_id,
                        final_message="Circuit breaker triggered — agent appears stuck.",
                        turns=turns, total_tokens=total_tokens,
                        status="circuit_break",
                    )

            try:
                response = await client.chat.complete_async(
                    model=self.model,
                    messages=conversation,
                    tools=tool_schemas if tool_schemas else None,
                )
            except Exception as e:
                logger.error(f"LLM call failed: {e}")
                if guardrails:
                    guardrails.record_error()
                turns.append(Turn(
                    turn_number=step, input_tokens=0, output_tokens=0,
                    tool_calls=[], duration_ms=0, error=str(e),
                ))
                return AgentResult(
                    task_id=task_id, loop_id=loop_id,
                    final_message=f"Error: {e}", turns=turns,
                    total_tokens=total_tokens, status="error",
                )

            duration_ms = int((time.monotonic() - start) * 1000)
            choice = response.choices[0]
            msg = choice.message

            # Track tokens
            usage = response.usage
            turn_tokens = (usage.prompt_tokens or 0) + (usage.completion_tokens or 0)
            total_tokens += turn_tokens

            # Check budget
            if total_tokens > budget_remaining:
                turns.append(Turn(
                    turn_number=step, input_tokens=usage.prompt_tokens or 0,
                    output_tokens=usage.completion_tokens or 0,
                    tool_calls=[], duration_ms=duration_ms,
                ))
                return AgentResult(
                    task_id=task_id, loop_id=loop_id,
                    final_message="Budget exhausted for this loop run.",
                    turns=turns, total_tokens=total_tokens,
                    status="budget_exhausted",
                )

            # No tool calls — final response
            if not msg.tool_calls:
                if guardrails:
                    guardrails.record_success()
                turns.append(Turn(
                    turn_number=step, input_tokens=usage.prompt_tokens or 0,
                    output_tokens=usage.completion_tokens or 0,
                    tool_calls=[], duration_ms=duration_ms,
                ))
                conversation.append({"role": "assistant", "content": msg.content})
                return AgentResult(
                    task_id=task_id, loop_id=loop_id,
                    final_message=msg.content or "",
                    turns=turns, total_tokens=total_tokens,
                    status="completed",
                )

            # Execute tool calls
            tool_call_records = []
            assistant_msg = {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ],
            }
            conversation.append(assistant_msg)

            for tc in msg.tool_calls:
                tool_name = tc.function.name
                tool = tools.get(tool_name)

                if not tool:
                    result_content = f"Error: Unknown tool '{tool_name}'"
                    if guardrails:
                        guardrails.record_error()
                else:
                    # Check approval
                    if approval_manager:
                        try:
                            args_for_approval = json.loads(tc.function.arguments)
                        except json.JSONDecodeError:
                            args_for_approval = {}
                        approval = await approval_manager.request_approval(
                            tool_name, args_for_approval
                        )
                        if approval == ApprovalResult.DENIED:
                            result_content = f"Tool '{tool_name}' was denied by approval system."
                            tool_call_records.append({
                                "name": tool_name,
                                "arguments": tc.function.arguments,
                                "result": result_content,
                            })
                            conversation.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": result_content,
                            })
                            continue
                        elif approval == ApprovalResult.TIMEOUT:
                            result_content = f"Approval timeout for tool '{tool_name}'."
                            tool_call_records.append({
                                "name": tool_name,
                                "arguments": tc.function.arguments,
                                "result": result_content,
                            })
                            conversation.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": result_content,
                            })
                            continue

                    # Guardrail rate-limit check
                    if guardrails:
                        gr_verdict = guardrails.record_tool_call()
                        if gr_verdict == GuardrailVerdict.BREAK:
                            turns.append(Turn(
                                turn_number=step,
                                input_tokens=usage.prompt_tokens or 0,
                                output_tokens=usage.completion_tokens or 0,
                                tool_calls=tool_call_records,
                                duration_ms=duration_ms,
                            ))
                            return AgentResult(
                                task_id=task_id, loop_id=loop_id,
                                final_message="Rate limit exceeded — too many tool calls.",
                                turns=turns, total_tokens=total_tokens,
                                status="circuit_break",
                            )

                    try:
                        args = json.loads(tc.function.arguments)
                        result_content = await tool.execute(**args)
                        if guardrails:
                            guardrails.record_success()
                    except Exception as e:
                        result_content = f"Error executing {tool_name}: {e}"
                        if guardrails:
                            gr_verdict = guardrails.record_error()
                            if gr_verdict == GuardrailVerdict.BREAK:
                                turns.append(Turn(
                                    turn_number=step,
                                    input_tokens=usage.prompt_tokens or 0,
                                    output_tokens=usage.completion_tokens or 0,
                                    tool_calls=tool_call_records,
                                    duration_ms=duration_ms,
                                    error=str(e),
                                ))
                                return AgentResult(
                                    task_id=task_id, loop_id=loop_id,
                                    final_message=f"Too many consecutive errors. Last: {e}",
                                    turns=turns, total_tokens=total_tokens,
                                    status="circuit_break",
                                )

                tool_call_records.append({
                    "name": tool_name,
                    "arguments": tc.function.arguments,
                    "result": result_content[:2000],  # truncate large results
                })

                conversation.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result_content,
                })

            turns.append(Turn(
                turn_number=step,
                input_tokens=usage.prompt_tokens or 0,
                output_tokens=usage.completion_tokens or 0,
                tool_calls=tool_call_records,
                duration_ms=duration_ms,
            ))

        # Hit max steps
        return AgentResult(
            task_id=task_id, loop_id=loop_id,
            final_message="Reached maximum number of steps.",
            turns=turns, total_tokens=total_tokens,
            status="max_steps",
        )
