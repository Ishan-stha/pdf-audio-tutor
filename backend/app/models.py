"""Data shapes shared by the parser and the API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# What a piece of text is, which decides whether and how it is spoken.
#   text      ordinary content, spoken in its language
#   heading   a section title, spoken in its language
#   phonetic  a pronunciation guide such as "(bohN-zhoohr)", skipped by default
#   speaker   a dialogue label such as "Marc:", never spoken
Kind = Literal["text", "heading", "phonetic", "speaker"]
Gender = Literal["m", "f"]
Rect = tuple[float, float, float, float]


class Segment(BaseModel):
    id: str
    text: str = Field(description="What the voice says")
    lang: str = Field(description="ISO 639-1 code, e.g. 'en' or 'fr'")
    kind: Kind
    style: Literal["regular", "bold", "italic", "bolditalic"]
    speaker: str | None = None
    gender: Gender | None = None
    rects: list[Rect] = Field(default_factory=list, description="Boxes to highlight, PDF points, top-left origin")
    block: int
    group: int | None = Field(default=None, description="Same number: one card of phrase, pronunciation guide and meaning, in this order")


class Speaker(BaseModel):
    name: str
    gender: Gender | None = None
    reason: str | None = Field(default=None, description="Why the gender was chosen, for debugging")


class PageScript(BaseModel):
    page: int = Field(description="0-based page index")
    width: float
    height: float
    source: Literal["text", "ocr", "none"] = Field(description="Where the words came from: the PDF's text layer, OCR, or nowhere")
    needs_ocr: bool = Field(description="True when the page has no usable text layer and OCR could not read it")
    segments: list[Segment]
    speakers: list[Speaker] = Field(default_factory=list)
    end_speaker: str | None = Field(default=None, description="Speaker still talking at the end of the page")


class Book(BaseModel):
    id: str
    title: str
    filename: str
    pages: int
    base_lang: str = "en"
    target_lang: str = "fr"
    created_at: str
