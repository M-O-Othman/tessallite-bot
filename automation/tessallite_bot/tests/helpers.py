"""Shared test helpers."""

from tessallite_bot import routines


def switch_on_routines(coordinator) -> None:
    """Turn on every available routine, as the owner would before a loop runs."""
    for name, scenario in coordinator.config.scenarios.items():
        if scenario.enabled:
            routines.switch(coordinator, name, True, actor="test")
    coordinator.db.commit()
