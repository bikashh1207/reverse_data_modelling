"""Convert SVG diagrams to PNG and PDF.

Rendering goes through headless Chromium via Playwright rather than a native
rasteriser. CairoSVG and WeasyPrint both need cairo/pango system libraries that
are not present in every environment this has to run in, whereas a browser is
already available here and renders SVG exactly as a reviewer would see it in a
viewer — no font-substitution or filter-support surprises between the picture
you check and the picture you ship.

Every entry point degrades to a clear :class:`RenderUnavailable` rather than a
stack trace, because the SVG itself is always produced and is the primary
artefact; raster output is a convenience.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# Playwright resolves browsers from this path; it is preset in this environment
# and set explicitly here so the service also works when it is not.
DEFAULT_BROWSERS_PATH = "/opt/pw-browsers"


class RenderUnavailable(RuntimeError):
    """Raised when no browser is available to rasterise with."""


def find_chromium() -> str | None:
    """Locate a usable Chromium binary.

    Playwright pins an exact browser build per SDK version and refuses to run
    against a different one. A pre-provisioned image routinely carries a build
    that does not match whatever pip resolved, so rather than downloading a
    second copy of Chromium we find the one already present and pass it as an
    explicit ``executable_path``.

    Set ``CHROMIUM_EXECUTABLE`` to override.
    """
    override = os.environ.get("CHROMIUM_EXECUTABLE")
    if override and Path(override).exists():
        return override

    root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", DEFAULT_BROWSERS_PATH))
    candidates = [
        root / "chromium" / "chrome-linux" / "chrome",
        root / "chromium",  # symlink straight to the binary in some images
    ]
    for pattern in ("chromium-*/chrome-linux/chrome", "chromium_headless_shell-*/chrome-linux/headless_shell"):
        candidates.extend(sorted(root.glob(pattern), reverse=True))

    for candidate in candidates:
        if candidate.exists() and candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)

    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _browser_available() -> bool:
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", DEFAULT_BROWSERS_PATH)
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        return False
    return find_chromium() is not None


def is_available() -> bool:
    return _browser_available()


def _launch(playwright: object) -> object:
    """Launch Chromium, pinning the executable we actually found."""
    args = ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"]
    executable = find_chromium()
    if executable:
        return playwright.chromium.launch(executable_path=executable, args=args)  # type: ignore[attr-defined]
    return playwright.chromium.launch(args=args)  # type: ignore[attr-defined]


def _html_wrapper(svg: str) -> str:
    """Wrap the SVG so the page is exactly the drawing, with no margin."""
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;background:#fff;}"
        "svg{display:block;}</style></head>"
        f"<body>{svg}</body></html>"
    )


def svg_to_png(svg: str, *, scale: float = 2.0) -> bytes:
    """Rasterise SVG to PNG at ``scale`` device pixels per CSS pixel."""
    if not _browser_available():
        raise RenderUnavailable(
            "No headless browser available. The SVG is still valid — open it directly, "
            "or install Playwright's Chromium to enable PNG output."
        )

    from playwright.sync_api import sync_playwright

    width, height = _svg_dimensions(svg)
    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_page(
                viewport={"width": int(width), "height": int(height)},
                device_scale_factor=scale,
            )
            page.set_content(_html_wrapper(svg), wait_until="load")
            element = page.query_selector("svg")
            # Screenshot the SVG element rather than the viewport, so the output
            # is cropped exactly to the drawing whatever the viewport rounding.
            return element.screenshot(omit_background=False) if element else page.screenshot()
        finally:
            browser.close()


def svg_to_pdf(svg: str) -> bytes:
    """Render SVG to a single-page PDF sized to the drawing."""
    if not _browser_available():
        raise RenderUnavailable(
            "No headless browser available, so PDF export is disabled. "
            "The SVG and Mermaid outputs are unaffected."
        )

    from playwright.sync_api import sync_playwright

    width, height = _svg_dimensions(svg)
    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_page(viewport={"width": int(width), "height": int(height)})
            page.set_content(_html_wrapper(svg), wait_until="load")
            return page.pdf(
                width=f"{width}px",
                height=f"{height}px",
                print_background=True,
                margin={"top": "0", "bottom": "0", "left": "0", "right": "0"},
            )
        finally:
            browser.close()


def html_to_pdf(html: str) -> bytes:
    """Render caller-supplied HTML to PDF.

    Backs ``POST /api/export/pdf``, where the frontend sends the diagram it has
    already rendered so the PDF matches what the user is looking at.
    """
    if not _browser_available():
        raise RenderUnavailable("No headless browser available for PDF rendering.")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            return page.pdf(print_background=True, format="A3", landscape=True)
        finally:
            browser.close()


def svg_to_data_uri(svg: str) -> str:
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _svg_dimensions(svg: str) -> tuple[float, float]:
    """Read width/height off the root element, falling back to a sane default."""
    import re

    width = re.search(r'<svg[^>]*\swidth="([\d.]+)"', svg)
    height = re.search(r'<svg[^>]*\sheight="([\d.]+)"', svg)
    if width and height:
        return (float(width.group(1)), float(height.group(1)))

    viewbox = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', svg)
    if viewbox:
        return (float(viewbox.group(1)), float(viewbox.group(2)))

    logger.warning("Could not determine SVG dimensions; defaulting to 1600x1200.")
    return (1600.0, 1200.0)
