"""Structured public specialties and recurring availability preferences."""
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RegularHours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weekday: int = Field(ge=0, le=6, strict=True, description="周一为0，周日为6；UTC+8")
    start: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    end: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_validator(mode="after")
    def nonempty(self):
        if self.start == self.end:
            raise ValueError("时段开始和结束时间不能相同")
        return self


def _tags(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("资料标签必须使用列表")
    normalized = []
    for tag in value:
        if not isinstance(tag, str) or not tag.strip() or not tag.strip().isprintable():
            raise ValueError("资料标签必须是非空文本")
        tag = tag.strip()
        if len(tag) > 40:
            raise ValueError("每个标签不能超过40字")
        if tag not in normalized:
            normalized.append(tag)
    if len(normalized) > 20:
        raise ValueError("每类最多20个标签")
    return normalized


class ProfilePreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heroes: list[str] | None = Field(default=None, max_length=20)
    rank_tags: list[str] | None = Field(default=None, max_length=20)
    regular_hours: list[RegularHours] | None = Field(default=None, max_length=14)

    @field_validator("heroes", "rank_tags", mode="before")
    @classmethod
    def clean_tags(cls, value):
        return _tags(value)

    @field_validator("regular_hours", mode="before")
    @classmethod
    def empty_hours(cls, value):
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("常驻时段必须使用列表")
        return value

    @field_validator("regular_hours")
    @classmethod
    def disjoint_hours(cls, value):
        intervals = []
        week = 7 * 1440
        for row in value or []:
            start = int(row.start[:2]) * 60 + int(row.start[3:])
            end = int(row.end[:2]) * 60 + int(row.end[3:])
            begin = row.weekday * 1440 + start
            finish = row.weekday * 1440 + end + (1440 if end < start else 0)
            if finish > week:
                intervals.extend(((begin, week), (0, finish - week)))
            else:
                intervals.append((begin, finish))
        previous_end = -1
        for begin, finish in sorted(intervals):
            if begin < previous_end:
                raise ValueError("常驻时段不能重叠，包括跨午夜的部分")
            previous_end = finish
        return value


class PublicProfileDetails(ProfilePreferences):
    voice_url: str | None = None
    voice_duration_seconds: float | None = None
    heroes: list[str] = Field(default_factory=list, max_length=20)
    rank_tags: list[str] = Field(default_factory=list, max_length=20)
    regular_hours: list[RegularHours] = Field(default_factory=list, max_length=14)
