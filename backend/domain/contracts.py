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


class DeferIn(BaseModel):
    # 省略时由引擎选取两门同时满足的最早分钟（题面锚点会从第 6 分钟顺延到第 7 分钟）
    minute: int | None = Field(default=None, ge=1, le=45)
    reason: Note | None = None


class DryClothIn(BaseModel):
    cloth_code: Code | None = None
    note: Note | None = None


class CancelIn(BaseModel):
    reason: Note | None = None


class ChangeIn(BaseModel):
    # 换班：可改接收组 / 条区 / 目标分钟；留空表示沿用原预约字段，派生新班次。
    # 新接收组与原离开组相同的校验在 lifecycle 构造 BookingIn 时完成。
    next_group: Code | None = None
    zone_code: Code | None = None
    minute: int | None = Field(default=None, ge=1, le=45)
    reason: Note | None = None
