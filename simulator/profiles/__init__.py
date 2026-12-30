"""Registry of simulated target profiles (internal to simulator package)."""

from __future__ import annotations

from .base import TargetProfile
from .stm32f103 import STM32F103_PROFILE
from .stm32f411 import STM32F411_PROFILE

PROFILES: dict[str, TargetProfile] = {
    STM32F103_PROFILE.key: STM32F103_PROFILE,
    STM32F411_PROFILE.key: STM32F411_PROFILE,
}


def get_profile(name: str) -> TargetProfile:
    key = name.strip().lower()
    if key not in PROFILES:
        available = ", ".join(sorted(PROFILES))
        raise KeyError(f"Unknown simulated target '{name}'. Available: {available}")
    return PROFILES[key]


def list_profiles() -> list[str]:
    return sorted(PROFILES)
