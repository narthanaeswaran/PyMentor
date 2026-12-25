"""Unit tests for global Python resource grounding."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from backend.configuration.grounding import (
    extract_targets,
    fetch_pypi_resource,
    fetch_stdlib_resource,
    format_grounded_context,
    gather_python_resources,
)


def test_extract_targets_detects_stdlib_pypi_and_pep() -> None:
    stdlib, packages, peps = extract_targets(
        "How do I use asyncio and fastapi while following PEP 8?"
    )
    assert "asyncio" in stdlib
    assert "fastapi" in packages
    assert peps == [8]


def test_fetch_stdlib_resource_returns_official_docs() -> None:
    res = fetch_stdlib_resource("pathlib")
    assert res is not None
    assert res.url == "https://docs.python.org/3/library/pathlib.html"
    assert "standard library" in res.summary.lower()


@patch("backend.configuration.grounding.requests.get")
def test_fetch_pypi_resource_reads_version_and_summary(mock_get: MagicMock) -> None:
    fetch_pypi_resource.cache_clear()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "info": {
            "name": "fastapi",
            "version": "0.115.0",
            "summary": "FastAPI framework, high performance.",
            "requires_python": ">=3.8",
        }
    }
    mock_get.return_value = mock_resp

    res = fetch_pypi_resource("fastapi")
    assert res is not None
    assert "0.115.0" in res.title
    assert res.url == "https://pypi.org/project/fastapi/"
    assert "FastAPI framework" in res.summary


def test_gather_python_resources_falls_back_to_python3_docs_anchor() -> None:
    resources = gather_python_resources("What is a decorator?")
    assert len(resources) == 1
    assert resources[0].url == "https://docs.python.org/3/"
    formatted = format_grounded_context(resources)
    assert "Verified Global Python References" in formatted
