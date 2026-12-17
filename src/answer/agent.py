import os

from agents import Agent, ModelSettings, set_tracing_disabled
from openai.types.shared import Reasoning
from pydantic import BaseModel

class Claim(BaseModel):
    text: str
    quote: str
    chunk_id: str


class GeneratedAnswer(BaseModel):
    answer: str
    claims: list[Claim]


INSTRUCTIONS = (
    "Answer using only the evidence pack in the user message. "
    "Each claim is one sentence of the answer. "
    "quote must be a verbatim span from that claim's chunk. "
    "chunk_id must be an id from the pack. "
    'If the pack does not support an answer, set answer to "I don\'t know" and claims to an empty list.'
)


def configure() -> None:
    """Call once at process start, before any Runner.run."""
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set")
    # Questions and evidence are stored in the local traces table.
    set_tracing_disabled(True)


def build_answer_agent() -> Agent:
    """Model comes from OPENAI_DEFAULT_MODEL, otherwise the SDK default (gpt-5.6-luna)."""
    return Agent(
        name="answer",
        instructions=INSTRUCTIONS,
        model_settings=ModelSettings(
            reasoning=Reasoning(effort="low"),
            verbosity="low",
        ),
        output_type=GeneratedAnswer,
    )


answer_agent = build_answer_agent()
