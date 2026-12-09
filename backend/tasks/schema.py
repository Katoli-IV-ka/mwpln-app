from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PROJECTS = Literal["", "Дизайн", "Разработка", "Бренд", "Маркетинг"]
CLOCK = r"^$|^([01][0-9]|2[0-3]):[0-5][0-9]$"


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    text: str = Field(min_length=1, max_length=1000)
    description: str = Field(default="", max_length=8000)
    project: PROJECTS = ""
    date: str = Field(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$")
    time: str = Field(default="", pattern=CLOCK)
    timeEnd: str = Field(default="", pattern=CLOCK)
    homeBlock: str = Field(default="", max_length=160)
    completed: bool = False

    @model_validator(mode="after")
    def check_schedule(self):
        if self.date:
            date.fromisoformat(self.date)
        if self.timeEnd and (not self.time or self.timeEnd <= self.time):
            raise ValueError("Время окончания должно быть позже начала")
        return self
