"""Global Python resource lookup (docs.python.org, PyPI, PEPs, and stdlib) for grounded answers."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import importlib
import inspect
import re
import sys

import requests

REQUEST_TIMEOUT_SECONDS = 2.5

COMMON_PACKAGES: dict[str, str] = {
    "bs4": "beautifulsoup4",
    "beautifulsoup4": "beautifulsoup4",
    "celery": "celery",
    "django": "Django",
    "dotenv": "python-dotenv",
    "python-dotenv": "python-dotenv",
    "fastapi": "fastapi",
    "flask": "Flask",
    "google-genai": "google-genai",
    "genai": "google-genai",
    "httpx": "httpx",
    "langchain": "langchain",
    "matplotlib": "matplotlib",
    "numpy": "numpy",
    "np": "numpy",
    "opencv": "opencv-python",
    "cv2": "opencv-python",
    "pandas": "pandas",
    "pd": "pandas",
    "pillow": "pillow",
    "pil": "pillow",
    "playwright": "playwright",
    "polars": "polars",
    "pydantic": "pydantic",
    "pygame": "pygame",
    "pytest": "pytest",
    "pytorch": "torch",
    "torch": "torch",
    "requests": "requests",
    "rich": "rich",
    "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "scipy": "scipy",
    "seaborn": "seaborn",
    "selenium": "selenium",
    "sqlalchemy": "SQLAlchemy",
    "streamlit": "streamlit",
    "sympy": "sympy",
    "tensorflow": "tensorflow",
    "tkinter": "tkinter",
    "typer": "typer",
    "uvicorn": "uvicorn",
}

PIP_INSTALL_RE = re.compile(r"\bpip\s+install\s+([a-zA-Z0-9_.\-]+)")
IMPORT_RE = re.compile(r"(?:^|\s)(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_]*)")
PEP_RE = re.compile(r"\bpep[\s\-]*(\d{1,4})\b", re.IGNORECASE)
WORD_RE = re.compile(r"\b[a-zA-Z_][a-zA-Z0-9_\-]{1,35}\b")


@dataclass(frozen=True)
class GroundedResource:
    """A verified global Python reference attached to a response."""

    title: str
    url: str
    summary: str
    source_type: str  # "stdlib", "pypi", "pep"


def extract_targets(query: str) -> tuple[list[str], list[str], list[int]]:
    """Identify stdlib modules, PyPI packages, and PEP numbers mentioned in a query."""
    stdlib_names = getattr(sys, "stdlib_module_names", frozenset())
    lowered = query.lower()
    words = [w.lower() for w in WORD_RE.findall(lowered)]

    found_stdlib: list[str] = []
    found_packages: list[str] = []

    for match in IMPORT_RE.findall(query):
        mod = match.lower()
        if mod in stdlib_names and mod not in found_stdlib:
            found_stdlib.append(mod)
        elif mod in COMMON_PACKAGES and COMMON_PACKAGES[mod] not in found_packages:
            found_packages.append(COMMON_PACKAGES[mod])

    for pkg in PIP_INSTALL_RE.findall(query):
        clean_pkg = pkg.strip()
        if clean_pkg and clean_pkg not in found_packages:
            found_packages.append(clean_pkg)

    for word in words:
        if word in stdlib_names and not word.startswith("_"):
            # Skip overly generic English words unless used in an import/stdlib context.
            if word in {
                "time",
                "copy",
                "code",
                "string",
                "math",
                "json",
                "re",
                "os",
                "sys",
                "io",
                "csv",
                "enum",
                "glob",
                "http",
                "html",
                "path",
                "test",
                "text",
                "type",
                "web",
                "zip",
            } and f"{word}." not in lowered and f"import {word}" not in lowered and f"module" not in lowered:
                continue
            if word not in found_stdlib:
                found_stdlib.append(word)
        if word in COMMON_PACKAGES:
            canonical = COMMON_PACKAGES[word]
            if canonical not in found_packages and canonical != "tkinter":
                found_packages.append(canonical)
            elif canonical == "tkinter" and "tkinter" not in found_stdlib:
                found_stdlib.append("tkinter")

    peps: list[int] = []
    for pep_str in PEP_RE.findall(query):
        pep_num = int(pep_str)
        if pep_num not in peps:
            peps.append(pep_num)

    return found_stdlib[:3], found_packages[:3], peps[:2]


@lru_cache(maxsize=64)
def fetch_stdlib_resource(module_name: str) -> GroundedResource | None:
    """Read verified Python standard library metadata & official docs URL."""
    if module_name not in getattr(sys, "stdlib_module_names", frozenset()):
        return None

    doc_url = f"https://docs.python.org/3/library/{module_name}.html"
    summary_parts: list[str] = [f"Python {sys.version.split()[0]} built-in standard library module."]

    try:
        mod = importlib.import_module(module_name)
        doc = inspect.getdoc(mod)
        if doc:
            first_para = doc.strip().split("\n\n")[0].replace("\n", " ")
            summary_parts.append(first_para[:260])
        exported = getattr(mod, "__all__", None)
        if isinstance(exported, (list, tuple)) and exported:
            sample = ", ".join(str(x) for x in exported[:10])
            summary_parts.append(f"Key symbols: {sample}.")
    except Exception:
        pass

    return GroundedResource(
        title=f"Python Docs: {module_name} (stdlib)",
        url=doc_url,
        summary=" ".join(summary_parts),
        source_type="stdlib",
    )


@lru_cache(maxsize=64)
def fetch_pypi_resource(package_name: str) -> GroundedResource | None:
    """Fetch verified package metadata from the official PyPI JSON API."""
    url = f"https://pypi.org/pypi/{package_name}/json"
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
        if resp.status_code != 200:
            return None
        data = resp.json()
        info = data.get("info") or {}
        name = info.get("name") or package_name
        version = info.get("version") or "unknown"
        summary = (info.get("summary") or "").strip()
        requires_python = (info.get("requires_python") or "").strip()
        project_url = f"https://pypi.org/project/{name}/"

        details = f"Latest PyPI release: {version}."
        if requires_python:
            details += f" Requires Python {requires_python}."
        if summary:
            details += f" {summary}"

        return GroundedResource(
            title=f"PyPI: {name} {version}",
            url=project_url,
            summary=details[:320],
            source_type="pypi",
        )
    except Exception:
        return None


@lru_cache(maxsize=32)
def fetch_pep_resource(pep_number: int) -> GroundedResource | None:
    """Fetch verified PEP metadata from peps.python.org."""
    pep_slug = f"pep-{pep_number:04d}"
    pep_url = f"https://peps.python.org/{pep_slug}/"
    try:
        resp = requests.get(
            "https://peps.python.org/api/peps.json",
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if resp.status_code == 200:
            entry = resp.json().get(str(pep_number))
            if isinstance(entry, dict):
                title = entry.get("title") or f"PEP {pep_number}"
                status = entry.get("status") or "Unknown"
                pep_type = entry.get("type") or "PEP"
                return GroundedResource(
                    title=f"PEP {pep_number}: {title}",
                    url=entry.get("url") or pep_url,
                    summary=f"Official Python Enhancement Proposal ({pep_type}, Status: {status}).",
                    source_type="pep",
                )
    except Exception:
        pass

    return GroundedResource(
        title=f"PEP {pep_number}",
        url=pep_url,
        summary="Official Python Enhancement Proposal index reference.",
        source_type="pep",
    )


def gather_python_resources(query: str) -> list[GroundedResource]:
    """Gather verified global Python references for the user's question."""
    stdlib_mods, packages, peps = extract_targets(query)
    if not (stdlib_mods or packages or peps):
        # Always provide the official Python 3 documentation anchor for core questions.
        return [
            GroundedResource(
                title=f"Official Python {sys.version_info.major}.{sys.version_info.minor} Documentation",
                url="https://docs.python.org/3/",
                summary=(
                    f"Runtime environment: Python {sys.version.split()[0]}. "
                    "Refer to official Python 3 docs and PEPs for authoritative behavior."
                ),
                source_type="stdlib",
            )
        ]

    resources: list[GroundedResource] = []
    for mod in stdlib_mods:
        item = fetch_stdlib_resource(mod)
        if item is not None:
            resources.append(item)

    with ThreadPoolExecutor(max_workers=4) as pool:
        pkg_futures = [pool.submit(fetch_pypi_resource, pkg) for pkg in packages]
        pep_futures = [pool.submit(fetch_pep_resource, pep) for pep in peps]

        for fut in pkg_futures:
            item = fut.result()
            if item is not None:
                resources.append(item)
        for fut in pep_futures:
            item = fut.result()
            if item is not None:
                resources.append(item)

    return resources


def format_grounded_context(resources: list[GroundedResource]) -> str:
    """Format verified global references for injection into the LLM prompt."""
    if not resources:
        return ""
    lines = [
        "[Verified Global Python References — treat these facts, versions, and URLs as authoritative ground truth]:"
    ]
    for res in resources:
        lines.append(f"- {res.title} ({res.url}): {res.summary}")
    return "\n".join(lines)
