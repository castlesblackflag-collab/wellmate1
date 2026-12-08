"""remember and forget: how Sage keeps its picture of a person up to date.

What Sage already knows arrives in its context at the start of each turn, so there's no
"read profile" tool. These two change it, and both act only on the signed-in person.
"""

from pydantic import BaseModel, Field

from engine.types import ToolResult
from memory.store import MemoryStore, ProfileFact
from tools.base import Tool, ToolContext

KEY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"


class Remember(Tool):
    name = "remember"
    description = (
        "Save a durable fact or preference the person has shared, so you can use it in future "
        "conversations: goals, routines, what has or hasn't helped, how they like to be talked to, "
        "conditions they've told you about in a way that suggests they want you to keep it in mind. "
        "Use a short stable key (e.g. sleep_goal, prefers_short_answers, tried_meditation) and the "
        "same key to update a fact that changed. Don't save passing moods, guesses or things you "
        "inferred. Only save sensitive topics (suicidality, self-harm, trauma, abuse, substance use, "
        "eating disorders, sexual orientation, gender identity) if the person explicitly asks you to "
        "remember them. Don't announce every save; a brief mention is enough when it's natural."
    )
    activity_label = "Making a note"
    writes_user_data = True

    class Input(BaseModel):
        key: str = Field(pattern=KEY_PATTERN, description="snake_case label, e.g. sleep_goal")
        value: str = Field(min_length=1, max_length=300, description="The fact, in plain words")

    def __init__(self, memory: MemoryStore):
        self.memory = memory

    async def run(self, args: "Remember.Input", ctx: ToolContext) -> ToolResult:
        await self.memory.upsert_fact(ctx.user_id, ProfileFact(key=args.key, value=args.value, source="sage"))
        return ToolResult(content=f"Saved {args.key}.")


class Forget(Tool):
    name = "forget"
    description = (
        "Remove something you remembered about the person, by its key. Use it when they ask you to "
        "forget something, or when a saved fact is no longer true and shouldn't be replaced."
    )
    activity_label = "Updating my notes"
    writes_user_data = True

    class Input(BaseModel):
        key: str = Field(pattern=KEY_PATTERN)

    def __init__(self, memory: MemoryStore):
        self.memory = memory

    async def run(self, args: "Forget.Input", ctx: ToolContext) -> ToolResult:
        profile = await self.memory.get_profile(ctx.user_id)
        if not any(f.key == args.key for f in profile.facts):
            return ToolResult(content=f"Nothing was saved under {args.key}.")
        await self.memory.forget_fact(ctx.user_id, args.key)
        return ToolResult(content=f"Forgot {args.key}.")
