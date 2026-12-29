"""Public schemas for the browser and mobile clients. Keep file paths private."""
from typing import Literal
from pydantic import BaseModel, Field


class ImageInfo(BaseModel):
    width: int
    height: int
    format: str
    bytes: int
    page: int


class Analysis(BaseModel):
    image_count: int
    image_bytes: int
    text_bytes: int = Field(description="页面内容流的压缩字节估计，包含绘图指令")
    duplicate_count: int
    savings_estimate: float
    images: list[ImageInfo]


class TextBlock(BaseModel):
    id: str
    type: str
    text: str
    bbox: tuple[float,float,float,float] = Field(description="原页面左上为原点，顺序为左、上、右、下")
    confidence: float
    candidates: list[str]
    edited: bool


class Processing(BaseModel):
    rotation: int
    confidence: float
    enhanced: bool
    unwarped: bool = False
    engine: str | None = None
    recovered_lines: int = 0


class Page(BaseModel):
    width: float
    height: float
    warnings: list[str]
    processing: list[Processing]
    blocks: list[TextBlock]


class PageQuality(BaseModel):
    page: int = Field(ge=1)
    ssim: float
    drift: float = Field(description="抽样 OCR 文本变化比例")
    edge_error: float | None = None


class SizeVersion(BaseModel):
    size: int
    checks: list[PageQuality]


class LayoutCheck(BaseModel):
    page: int = Field(ge=1)
    pixels_equal: bool = Field(description="本机原稿与 DOCX 预览按最高 108 dpi、长边最多 1400 像素渲染的 RGB 是否相同")
    positioned: bool
    raster_text: bool = Field(description="部分特殊符号或图中文字作为图形保留")
    editable_chars: int = Field(description="导出为文字的非空白字符数，包含表格")
    tables: int = Field(description="原生 Word 表格数")
    graphics: bool


class Output(BaseModel):
    size: int
    format: Literal["docx","pdf","txt"]
    preview: bool
    ratio: float
    mode: Literal["lossless","balanced","strong","original"] | None = None
    checks: list[PageQuality] | None = None
    layout_checks: list[LayoutCheck] | None = None
    target_bytes: int | None = None
    target_met: bool | None = None
    target_version: SizeVersion | None = None


class TaskView(BaseModel):
    id: str
    filename: str
    ocr_mode: Literal["fast","smart","accurate"] = "smart"
    kind: Literal["pdf-to-word","compress","ocr","analyze"]
    size: int
    status: Literal["queued","running","done","failed"]
    progress: int = Field(ge=0,le=100)
    message: str
    page_count: int
    analysis: Analysis | None
    warnings: list[str]
    pages: list[Page]
    elapsed: float
    error: str | None = None
    recoverable: bool = Field(default=False,description="导出或重识别出错，校对内容仍可编辑和重试")
    result: Output | None = None


class Health(BaseModel):
    status: Literal["ok"]
    orientation: bool
    paddle: bool
    lan: str | None
