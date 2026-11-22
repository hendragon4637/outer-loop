"""Intentionally incomplete test product. Do not pre-implement acceptance."""
from dataclasses import dataclass, field

@dataclass
class Inventory:
    stock: dict[str, int] = field(default_factory=dict)

    def available(self, sku: str) -> int:
        return self.stock.get(sku, 0)
