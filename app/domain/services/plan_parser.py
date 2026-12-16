from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Literal


_TRAILING_TIME = re.compile(r"^(?P<name>.*)\s+(?P<time>\d{1,2}:\d{2}|\d{1,2}-\d{1,2})$")


@dataclass
class ParsedItem:
    text: str
    kind: Literal["main", "checkbox"]
    number: int
    sub_items: list[str] = field(default_factory=list)


@dataclass
class ProcessedBlock:
    name: str
    time_label: str | None
    items: list[ParsedItem]


@dataclass
class ParsedPlan:
    day_label: str
    blocks: list[ProcessedBlock]

    def all_items(self) -> list[ParsedItem]:
        return [item for block in self.blocks for item in block.items]


def parse_plan(raw_plan: str, day_label: str) -> ParsedPlan:
    blocks: list[ProcessedBlock] = []
    current: ProcessedBlock | None = None
    number = 0

    for line in raw_plan.splitlines():
        if not line.strip():
            continue

        if line.startswith("— "):
            if current and current.items and current.items[-1].kind == "main":
                current.items[-1].sub_items.append(line[2:])
                continue
            current = _ensure_block(current, blocks)
            number += 1
            current.items.append(
                ParsedItem(text=line, kind="main", number=number, sub_items=[])
            )
            continue

        if line.startswith("[-] ") or line.startswith("@ ") or line.startswith("- "):
            current = _ensure_block(current, blocks)
            if line.startswith("[-] "):
                kind: Literal["main", "checkbox"] = "checkbox"
                text = line[4:]
            elif line.startswith("@ "):
                kind = "checkbox"
                text = line[2:]
            else:
                kind = "main"
                text = line[2:]
            number += 1
            current.items.append(
                ParsedItem(
                    text=text,
                    kind=kind,
                    number=number,
                    sub_items=[],
                )
            )
            continue

        current = _block_from_heading(line)
        blocks.append(current)

    return ParsedPlan(day_label=day_label, blocks=blocks)


def _ensure_block(
    current: ProcessedBlock | None, blocks: list[ProcessedBlock]
) -> ProcessedBlock:
    if current is None:
        current = ProcessedBlock(name="Без названия", time_label=None, items=[])
        blocks.append(current)
    return current


def _block_from_heading(line: str) -> ProcessedBlock:
    match = _TRAILING_TIME.fullmatch(line)
    if match is None:
        return ProcessedBlock(name=line, time_label=None, items=[])
    return ProcessedBlock(
        name=match.group("name"), time_label=match.group("time"), items=[]
    )
