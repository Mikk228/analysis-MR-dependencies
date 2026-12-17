from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # эт проверка всех открытых MR 
    iid: int | None = Field(default=None, gt=0, strict=True)
    sha: str | None = None
    mode: Literal["block", "warn", "off"] = "block"

    @model_validator(mode="after")
    def check_sha(self):
        if self.sha is None:
            return self

        if self.iid is None:
            raise ValueError("укажите номер MR (iid)")

        if len(self.sha) not in (40, 64):
            raise ValueError("SHA должен быть либо из 40 либо из 60 символов")

        for symbol in self.sha:
            if symbol not in "0123456789abcdef":
                raise ValueError("SHA должен состоять только из цифр (0-9) и букв (a-f)")

        return self
