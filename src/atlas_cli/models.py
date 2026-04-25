from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Course:
    course_code: str  # e.g. "EECS280"
    course_code_spaced: str  # e.g. "EECS 280"
    title: str
    offered_terms: list[int] = field(default_factory=list)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Course:
        return cls(
            course_code=d["course_code"],
            course_code_spaced=d.get("course_code_spaced", d["course_code"]),
            title=d.get("title", ""),
            offered_terms=list(d.get("offered_terms") or []),
        )


@dataclass
class Instructor:
    first_name: str
    last_name: str
    username: str  # uniqname

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Instructor:
        return cls(
            first_name=d.get("first_name", ""),
            last_name=d.get("last_name", ""),
            username=d.get("username", ""),
        )


@dataclass
class Major:
    description: str
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Major:
        return cls(description=d.get("description", ""), raw=d)
