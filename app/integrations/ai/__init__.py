from typing import Protocol


class AiProvider(Protocol):
    async def complete(self, prompt: str) -> str: ...


class MockAiProvider:
    async def complete(self, prompt: str) -> str:
        return f"[mock] {prompt[:80]}"


def get_ai_provider() -> AiProvider:
    # Only the mock exists today. AI_PROVIDER will choose once there are more.
    return MockAiProvider()
