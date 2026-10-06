"""
Thin LLM helper shared by every node -- and the one place provider choice
lives, so no node ever imports a vendor SDK directly.

Uses LangChain's `init_chat_model`, which resolves a (provider, model) pair
to whichever integration package is installed for that provider
(langchain-anthropic, langchain-openai, langchain-google-genai, ...) at
call time. Swapping providers is a config change (env vars, or a per-call
override read out of graph config -- see nodes.py's `_llm_kwargs`), never a
code change: nothing in nodes.py, graph.py, or the prompts imports or
references a specific vendor.
"""

from __future__ import annotations

import json
import os
from typing import Any, TypeVar

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, ValidationError

SchemaT = TypeVar("SchemaT", bound=BaseModel)

# "provider:model" or separate env vars -- either works, see get_llm() below.
DEFAULT_PROVIDER = os.environ.get("OUTER_LOOP_PROVIDER", "anthropic")
DEFAULT_MODEL = os.environ.get("OUTER_LOOP_MODEL", "claude-sonnet-4-6")


def get_llm(
    model: str | None = None,
    provider: str | None = None,
    callbacks: list | None = None,
) -> BaseChatModel:
    """Every call site should pass the Langfuse callback handler through
    here so no LLM call in the graph goes untraced.

    `model` may itself be a "provider:model" string (e.g.
    "openai:gpt-4o-mini"), in which case `provider` is ignored -- this
    mirrors init_chat_model's own resolution rules.
    """
    return init_chat_model(
        model=model or DEFAULT_MODEL,
        model_provider=provider or DEFAULT_PROVIDER,
        temperature=0.4,
        callbacks=callbacks or [],
    )


def _content_to_text(content: Any) -> str:
    """Extract plain text from response content. Anthropic-style
    providers return a bare str; others (e.g. Gemini via
    langchain-google-genai) return a list of content blocks like
    [{'type': 'text', 'text': '...'}]. Concatenate the text parts so
    downstream JSON parsing sees the same shape either way."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
            elif hasattr(block, "text") and isinstance(block.text, str):
                parts.append(block.text)
        if parts:
            return "".join(parts)
    return str(content)


def call_json(llm: BaseChatModel, prompt: str) -> dict[str, Any]:
    """Call the model and parse its response as JSON. Raises with the raw
    text attached if parsing fails, rather than silently returning {}."""
    try:
        response = llm.invoke(prompt)
    except Exception as exc:
        # Transport-level failures (500s, timeouts, connection errors) must
        # flow through the same retry-then-escalate path as bad output --
        # never propagate as an uncaught exception that kills the resume.
        raise ValueError(f"Model call failed: {exc}") from exc
    text = _content_to_text(response.content)
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.lower().startswith("json"):
            text = text.split("\n", 1)[1] if "\n" in text else ""
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Model did not return valid JSON: {text!r}") from exc


class InvalidAgenticOutput(Exception):
    """Raised by call_json_validated when an LLM's output can't be parsed
    as JSON, or doesn't validate against the expected schema, even after
    one retry with the error fed back to the model. Every node that calls
    call_json_validated must catch this and turn it into an escalation --
    it must never reach a router as an uncaught exception."""

    def __init__(self, message: str, last_raw: str):
        super().__init__(message)
        self.last_raw = last_raw


def call_json_validated(
    llm: BaseChatModel, prompt: str, schema: type[SchemaT], *, retries: int = 1
) -> SchemaT:
    """call_json, but the result is validated against `schema` before any
    node trusts it. This is the enforcement point for the rule "agentic
    nodes only ever hand deterministic routers validated, typed data" --
    call_json alone only guarantees valid JSON, not the right shape.

    On a parse or schema failure, retries once with the error appended to
    the prompt (models are usually one nudge away from valid output). On
    a second failure, raises InvalidAgenticOutput rather than letting a
    malformed dict propagate into state.
    """
    attempt_prompt = prompt
    last_error: Exception | None = None
    last_raw = "<no response received>"
    for _ in range(retries + 1):
        try:
            raw = call_json(llm, attempt_prompt)
            last_raw = json.dumps(raw)
        except ValueError as exc:
            last_error = exc
            last_raw = str(exc)
            attempt_prompt = (
                f"{prompt}\n\nYour previous response could not be parsed as JSON: "
                f"{exc}\nReturn ONLY valid JSON, no commentary, no markdown code fences."
            )
            continue
        try:
            return schema(**raw)
        except ValidationError as exc:
            last_error = exc
            attempt_prompt = (
                f"{prompt}\n\nYour previous response did not match the required "
                f"schema:\n{exc}\nReturn ONLY valid JSON matching that schema."
            )
    raise InvalidAgenticOutput(str(last_error), last_raw)
