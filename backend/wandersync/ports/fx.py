"""Outbound port for exchange rates."""
from __future__ import annotations

from decimal import Decimal
from typing import Protocol


class RateProvider(Protocol):
    def get_rate(self, base: str, quote: str) -> Decimal:
        """Return how many ``quote`` units one ``base`` unit buys.

        Raises FXUnavailable if no rate can be produced.
        """
        ...
