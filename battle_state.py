"""Opponent-capture lock state machine.

Correct screen order (confirmed by the user):
  selection screen -> VS screen -> battle -> result screen

- idle:     may capture once on the selection screen
- captured: selection captured, waiting for VS; never re-capture
- locked:   VS seen; battle in progress; never capture, however
            selection-like a mid-battle exchange screen looks
- result screen (seen twice in a row) records the outcome once
  and returns to idle. Time never unlocks.
- reset() returns to idle from anywhere (game error / crash).
"""
from __future__ import annotations


class BattleState:
    def __init__(self) -> None:
        self.state = "idle"
        self._result_streak = 0
        self._result_outcome = None

    def reset(self) -> str:
        self.state = "idle"
        self._result_streak = 0
        self._result_outcome = None
        return "reset"

    def observe(self, *, selection: bool, vs: bool,
                result: str | None) -> str | None:
        """Feed one screen classification; return an action or None.

        Actions: "capture", "lock", "win", "lose".
        """
        # Result screen: only meaningful after capture/lock, and only
        # after two consecutive sightings, so one false frame in battle
        # can neither unlock nor miscount.
        if result and self.state in ("captured", "locked"):
            if result == self._result_outcome:
                self._result_streak += 1
            else:
                self._result_outcome = result
                self._result_streak = 1
            if self._result_streak >= 2:
                outcome = result
                self.reset()
                return outcome
            return None
        self._result_streak = 0
        self._result_outcome = None

        if vs and self.state in ("idle", "captured"):
            self.state = "locked"
            return "lock"
        if selection and self.state == "idle":
            self.state = "captured"
            return "capture"
        return None
