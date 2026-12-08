from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

Code = Annotated[str, Field(min_length=3, max_length=30, pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")]
Contrast = Annotated[int, Field(ge=0, le=1000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]


class BookingIn(BaseModel):
    reference: Code
    zone_code: Code
    next_group: Code
    departing_group: Code
    vent_open: bool
    stroke_layers: int = Field(ge=1, le=4)

    @model_validator(mode="after")
    def groups_change(self):
        if self.next_group == self.departing_group:
            raise ValueError("A handover needs distinct incoming and departing groups")
        return self


class FadeIn(BaseModel):
    minute: int = Field(ge=1, le=45)
    contrasts: list[Contrast] = Field(min_length=3, max_length=5)
    adjacent_wet: bool


class DividerIn(BaseModel):
    minute: int = Field(ge=1, le=44)
    divider_code: Code


class AcceptIn(BaseModel):
    receiving_group: Code
    note: Note
