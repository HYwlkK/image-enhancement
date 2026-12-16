import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class EnhanceOptions(StrictModel):
    brightness: float = Field(default=1, ge=0.5, le=1.5)
    contrast: float = Field(default=1, ge=0.5, le=1.5)
    sharpness: float = Field(default=0, ge=0, le=2)


Intensity = Literal["gentle", "natural", "vivid"]
RestorationStrength = Literal["light", "standard", "strong"]


class TaskInput(StrictModel):
    image_id: str = Field(min_length=36, max_length=36)
    mode: Literal["anime", "enhance", "combined", "restore"] = "anime"
    style_id: str | None = "anime_hd"
    options: EnhanceOptions = Field(default_factory=EnhanceOptions)
    anime_strength: Intensity = "natural"
    restoration_strength: RestorationStrength = "standard"

    @model_validator(mode="after")
    def mode_options(self):
        if self.mode not in {"anime", "combined"} and self.anime_strength != "natural":
            raise ValueError("动漫强度仅可用于动漫模式")
        if self.mode != "restore" and self.restoration_strength != "standard":
            raise ValueError("修复强度仅可用于清晰化模式")
        if self.mode in {"enhance", "restore"} and self.style_id is not None:
            raise ValueError("增强或老照片清晰化时 style_id 必须为 null")
        if self.mode in {"anime", "restore"} and self.options != EnhanceOptions():
            raise ValueError("该模式不能设置增强参数")
        return self


class StyleParameters(StrictModel):
    model_id: Literal["sdxl_anime"]


class VideoTaskInput(StrictModel):
    source_image_id: str | None = Field(default=None, min_length=36, max_length=36)
    source_task_id: str | None = Field(default=None, min_length=36, max_length=36)
    motion_preset: Literal["revive", "glance", "blink", "smile", "turn"] = "revive"
    duration_seconds: Literal[3, 4, 5] = 5
    motion_intensity: Intensity = "natural"

    @model_validator(mode="after")
    def one_source(self):
        if (self.source_image_id is None) == (self.source_task_id is None):
            raise ValueError("请仅提供一个源图片或已完成的图片任务")
        return self


class Style(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    name: str = Field(min_length=1, max_length=40)
    description: str = Field(max_length=200)
    preset_version: str
    parameters: StyleParameters
    available: bool = True
    engine: str
    unavailable_reason: str | None = None


def load_styles(path: Path) -> dict[str, Style]:
    styles = [Style.model_validate(item) for item in json.loads(path.read_text("utf-8"))]
    if not styles or len({s.id for s in styles}) != len(styles):
        raise ValueError("风格配置至少需要一个预设，编号不能重复")
    return {s.id: s for s in styles}
