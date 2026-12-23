"""Keep the docs honest: links must resolve and every setting must be documented."""
import re

import pytest

from app.config import ROOT

DOCS = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *sorted((ROOT / "docs").glob("*.md"))]


def anchors(markdown: str) -> set[str]:
    """Heading anchors the way GitHub makes them."""
    headings = re.findall(r"^#+ (.+)$", markdown, re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_relative_links_resolve(doc):
    for link in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf-8")):
        if link.startswith("http"):
            continue
        path, _, anchor = link.partition("#")
        target = (doc.parent / path).resolve() if path else doc
        assert target.exists(), f"{doc.name} links to missing {link}"
        if anchor:
            assert anchor in anchors(target.read_text(encoding="utf-8")), f"{doc.name}: no heading for {link}"


def test_console_links_to_docs_that_exist():
    page = (ROOT / "console/static/index.html").read_text(encoding="utf-8")
    links = re.findall(r'href="https://github\.com/[^/]+/llm-canary/blob/main/([^"]+)"', page)
    assert links
    for link in links:
        assert (ROOT / link).exists(), link


def test_every_environment_variable_is_documented():
    code = "\n".join(p.read_text(encoding="utf-8") for d in ("app", "console", "loadgen") for p in (ROOT / d).glob("*.py"))
    names = set(re.findall(r'(?:env|environ\.get)\("([A-Z0-9_]+)"', code))
    assert "PROMPT_FILE" in names and "PROMETHEUS_URL" in names  # the pattern still finds them
    text = (ROOT / "docs/CONFIGURATION.md").read_text(encoding="utf-8")
    assert not {n for n in names if f"`{n}`" not in text}
