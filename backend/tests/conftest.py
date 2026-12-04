from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "samples"))

from make_sample import build  # noqa: E402


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory) -> Path:
    """Our own copyright-free sample lesson, built fresh for the test run."""
    return build(tmp_path_factory.mktemp("sample") / "sample.pdf")


@pytest.fixture(scope="session")
def sample_doc(sample_pdf):
    return pymupdf.open(sample_pdf)


@pytest.fixture()
def tmp_store(tmp_path, monkeypatch):
    from app import store
    monkeypatch.setattr(store, "BOOKS", tmp_path / "books")
    return store
