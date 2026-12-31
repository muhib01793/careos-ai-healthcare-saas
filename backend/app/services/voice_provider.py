"""Provider boundary for voice workflows; this project currently runs simulated only."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DispatchResult:
    provider: str
    status: str
    external_call_placed: bool
    simulated: bool


class VoiceProvider(Protocol):
    def dispatch(self, purpose: str) -> DispatchResult: ...


class SimulatedVoiceProvider:
    name = "simulated"

    def dispatch(self, purpose: str) -> DispatchResult:
        del purpose
        return DispatchResult(
            provider=self.name,
            status="simulated_queued",
            external_call_placed=False,
            simulated=True,
        )


voice_provider: VoiceProvider = SimulatedVoiceProvider()
