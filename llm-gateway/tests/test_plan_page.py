"""The progress page must not be able to invent a number.

Its first two versions both reported a defect count that was wrong - 1 of 26
closed by reading headings, 8 of 26 by reading the body for a bold marker -
while F-P17, F-P18 and F-P19 were all fixed and say so in prose. The page now
shows no fixed-versus-open split at all, and these tests hold that line.

The parser is also required to FAIL rather than thin out: a page that quietly
drops a section when a document is reshaped is the same defect as a control
that passes because nothing reached it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import plan_page  # noqa: E402

pytestmark = pytest.mark.operability


def test_every_source_document_parses() -> None:
    assert len(plan_page.checkpoints()) >= 8
    assert len(plan_page.waiting()) >= 8
    assert len(plan_page.decisions()) >= 20
    assert len(plan_page.architecture()) >= 20
    assert len(plan_page.findings()) >= 20
    assert plan_page.today().count("-") == 2


def test_the_page_claims_no_defect_status() -> None:
    """No fixed-versus-open anywhere, because no source records it."""
    for f in plan_page.findings():
        assert set(f) == {"id", "title"}, (
            "a status field reappeared; nothing in the repository records "
            "one reliably, so it would be invented")
    page = plan_page.build()
    for invented in ("Defects closed", "defects closed", "closed</span>"):
        assert invented not in page


def test_the_page_says_why_the_status_is_missing() -> None:
    """A gap stated beats a gap hidden - rule 2."""
    assert "no status field" in plan_page.build()


def test_a_reshaped_document_fails_the_build_rather_than_thinning_it() -> None:
    real = plan_page.read

    def empty(name: str) -> str:
        return "# nothing here\n"

    plan_page.read = empty
    try:
        with pytest.raises(plan_page.ShapeError):
            plan_page.checkpoints()
        with pytest.raises(plan_page.ShapeError):
            plan_page.decisions()
        with pytest.raises(plan_page.ShapeError):
            plan_page.findings()
    finally:
        plan_page.read = real


def test_a_missing_document_is_an_error_not_an_empty_panel() -> None:
    with pytest.raises(plan_page.ShapeError, match="missing"):
        plan_page.read("no-such-file.md")


def test_the_built_page_is_self_contained() -> None:
    """No CDN, no fonts, no network. It has to open from a file path."""
    page = plan_page.build()
    for remote in ("http://", "https://", "//cdn", "<iframe"):
        assert remote not in page, f"page reaches for {remote}"


def test_both_audiences_are_present() -> None:
    page = plan_page.build()
    assert 'data-view="exec"' in page and 'data-view="arch"' in page
    assert "For the CTO" in page and "For the architect" in page


def test_the_pending_work_is_shown_as_a_stack() -> None:
    page = plan_page.build()
    assert 'class="stack"' in page
    # Every item on the waiting list reaches the page, in the top stack or
    # behind the disclosure.
    for item in plan_page.waiting():
        assert item["what"][:28] in page


def test_the_checked_in_page_matches_its_sources() -> None:
    """The drift gate, as a test as well as a flag.

    dashboard/verify.py caught a stale test count this way; this is the same
    idea for the page built from the markdown.
    """
    out = Path(plan_page.OUT)
    if not out.exists():                                    # pragma: no cover
        pytest.skip("page not built in this checkout")
    import re
    strip = lambda s: re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", "", s)
    assert strip(out.read_text(encoding="utf-8")) == strip(plan_page.build()), (
        "dashboard/plan.html is stale - rerun python dashboard/plan_page.py")
