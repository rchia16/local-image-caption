import re
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
CaptionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
OpaqueID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
QuestionField = Literal["place", "activity"]
ContextField = Literal["place", "activity", "city", "occasion", "attendees"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Input):
    pass


class Observation(Input):
    visible_activity: Text | None
    scene: Text | None
    visible_signage: list[Text] = Field(max_length=8)
    visible_landmarks: list[Text] = Field(max_length=8)
    other_people_visible: bool
    specific_location_suggestion: Text | None
    activity_is_ambiguous: bool
    uncertainties: list[Text] = Field(max_length=8)


class Names(Input):
    names: tuple[Name, Name]


class Answer(Input):
    revision: int = Field(ge=0)
    action: Literal["confirm", "skip", "reopen"]
    value: Text | None = None


class ContextPatch(Input):
    revision: int = Field(ge=0)
    values: dict[ContextField, Text | None] = Field(min_length=1, max_length=5)


class MovePhotos(Input):
    source_id: OpaqueID
    source_revision: int = Field(ge=0)
    target_id: OpaqueID | None = None
    target_revision: int | None = Field(default=None, ge=0)
    photo_ids: list[OpaqueID] = Field(min_length=1, max_length=500)


class Tags(Input):
    revision: int = Field(ge=0)
    slots: dict[Literal["1", "2"], Literal["confirmed", "unknown", "unconfirmed"]]


class CaptionContent(Input):
    text: CaptionText | None
    use_as_example: bool = False


class CaptionEdit(CaptionContent):
    revision: int = Field(ge=0)


class CaptionWording(Input):
    revision: int = Field(ge=0)


class PairApproval(Input):
    revision: int = Field(ge=0)
    approved: bool
    edited_caption: CaptionContent | None = None


class PairExport(Input):
    event_id: OpaqueID
    revision: int = Field(ge=0)
    photo_ids: list[OpaqueID] = Field(min_length=1, max_length=50)


class ApprovedPhoto(Input):
    photo_id: OpaqueID
    approval_token: OpaqueID


class PdfExport(Input):
    photos: list[ApprovedPhoto] = Field(min_length=1, max_length=50)
    reviewed_only: bool = False


class CaptionChoice(Input):
    option: int = Field(ge=0, le=3)


class CaptureDateEdit(Input):
    revision: int = Field(ge=0)
    capture_date: date | None

    @field_validator("capture_date", mode="before")
    @classmethod
    def validate_date_format(cls, value):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)):
            raise ValueError("Use a calendar date in YYYY-MM-DD format")
        return value
