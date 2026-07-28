"""ER diagram rendering — SVG and Mermaid.

SVG is generated directly rather than shelling out to Graphviz. Two reasons:
``dot`` is not installed in every environment this has to run in (and apt
access is not guaranteed), and matching a specific reference diagram needs
exact control over card geometry, colour, and cardinality markers — control
that record-shaped Graphviz labels do not really give.

Layout is a coarse grid taken from ``config/chart_views.yaml``. Automatic
layout is available for datasets with no view spec, but a hand-placed grid is
what reproduces a reference drawing, and an ER diagram's readability depends
far more on sensible placement than on any force-directed cleverness.

Edges are routed orthogonally with per-edge channel offsets so parallel runs do
not overlap, and terminate in crow's-foot notation: a fan for "many", a bar for
"exactly one", a bar-and-circle for "zero or one".
"""

from __future__ import annotations

import functools
import html
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

from models.schemas import CDM, LDM, PDM

logger = logging.getLogger(__name__)

VIEWS_PATH = Path(__file__).resolve().parent.parent / "config" / "chart_views.yaml"

# Geometry. Tuned so an 8-entity model fits a landscape page legibly.
ROW_HEIGHT = 19
HEADER_HEIGHT = 26
CHAR_WIDTH = 6.4
MIN_CARD_WIDTH = 150
CARD_PADDING = 22
TYPE_COLUMN_MIN = 62
COLUMN_GAP = 130
ROW_GAP = 46
MARGIN = 46
TITLE_HEIGHT = 34
SELF_LOOP_REACH = 34   # how far a self-referencing loop extends left of its card


@dataclass
class Row:
    label: str
    type_text: str = ""
    is_primary_key: bool = False
    is_foreign_key: bool = False


@dataclass
class Card:
    key: str
    title: str
    rows: list[Row]
    header_fill: str
    body_fill: str
    border: str
    grid: tuple[int, int]
    x: float = 0.0
    y: float = 0.0
    name_width: float = 0.0
    type_width: float = 0.0

    @property
    def width(self) -> float:
        return self.name_width + self.type_width

    @property
    def height(self) -> float:
        return HEADER_HEIGHT + len(self.rows) * ROW_HEIGHT

    @property
    def cx(self) -> float:
        return self.x + self.width / 2

    @property
    def cy(self) -> float:
        return self.y + self.height / 2

    def row_y(self, index: int) -> float:
        return self.y + HEADER_HEIGHT + index * ROW_HEIGHT + ROW_HEIGHT / 2

    def row_index(self, label: str) -> int | None:
        lowered = label.casefold()
        for index, row in enumerate(self.rows):
            if row.label.casefold() == lowered:
                return index
        return None


@dataclass
class Edge:
    source: str
    target: str
    label: str = ""
    source_row: str | None = None
    target_row: str | None = None
    source_optional: bool = False
    many_at_source: bool = True
    self_loop: bool = False


@dataclass
class Diagram:
    title: str
    cards: list[Card] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)

    def card(self, key: str) -> Card | None:
        lowered = key.casefold()
        return next((c for c in self.cards if c.key.casefold() == lowered), None)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=4)
def load_views(path: str | None = None) -> dict[str, Any]:
    target = Path(path) if path else VIEWS_PATH
    if not target.exists():
        logger.warning("Chart views not found at %s; rendering with defaults.", target)
        return {}
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {}


def _colors(views: dict[str, Any], name: str | None) -> tuple[str, str, str]:
    palette = views.get("palette") or {}
    defaults = views.get("defaults") or {}
    entry = palette.get(name or "", {})
    return (
        entry.get("header", defaults.get("header_fill", "#e5e7eb")),
        entry.get("body", defaults.get("body_fill", "#f9fafb")),
        entry.get("border", defaults.get("border", "#6b7280")),
    )


# ---------------------------------------------------------------------------
# Diagram construction
# ---------------------------------------------------------------------------


def pdm_diagram(
    pdm: PDM,
    views: dict[str, Any] | None = None,
    glossary_columns: Sequence[Any] = (),
    profile: Any = None,
) -> Diagram:
    """Draw the physical model.

    ``glossary_columns`` supplies optionality. BigQuery DDL almost never
    declares NOT NULL, so the physical schema alone would render every
    relationship as "0 to many" — which is not merely imprecise, it is wrong
    for the mandatory ones. The glossary's ``is_nullable`` is the only place
    that information exists, so it is read from there when available.

    ``profile`` outranks the glossary, in one direction only: nulls actually
    observed in the data make a column optional whatever the glossary claims,
    while a column with no observed nulls is left as documented.
    """
    views = views if views is not None else load_views()
    spec = (views.get("models") or {}).get("pdm") or {}
    entity_spec = spec.get("entities") or {}
    optionality = _optionality_index(glossary_columns, profile)

    cards: list[Card] = []
    for index, entity in enumerate(pdm.entities):
        config = entity_spec.get(entity.name) or {}
        wanted = config.get("columns")
        columns = _select_columns(entity.columns, wanted)

        header, body, border = _colors(views, config.get("color"))
        cards.append(
            Card(
                key=entity.name,
                title=entity.name,
                rows=[
                    Row(
                        label=_key_suffix(column),
                        type_text=column.data_type,
                        is_primary_key=column.is_primary_key,
                        is_foreign_key=column.is_foreign_key,
                    )
                    for column in columns
                ],
                header_fill=header,
                body_fill=body,
                border=border,
                grid=tuple(config.get("grid") or _auto_grid(index)),
            )
        )

    edges = [
        Edge(
            source=rel.from_entity,
            target=rel.to_entity,
            label=_cardinality_label(rel, pdm, optionality),
            source_row=rel.from_column,
            target_row=rel.to_column,
            source_optional=_is_optional(rel, pdm, optionality),
            self_loop=rel.from_entity == rel.to_entity,
        )
        for rel in pdm.relationships
        if rel.type.value != "many-to-many"  # the physical edges already say this
    ]

    return _laid_out(Diagram(title=spec.get("title", "Physical Data Model"), cards=cards, edges=edges))


def _optionality_index(
    glossary_columns: Sequence[Any], profile: Any = None
) -> dict[tuple[str, str], bool]:
    """Map (table, column) -> nullable, from the glossary and then the data.

    The profile only ever writes ``True`` into this index. Observing nulls
    settles that a column is optional; observing none says only that this
    snapshot had none, so it must not overwrite a documented mandatory column
    with a claim the data cannot support.
    """
    index: dict[tuple[str, str], bool] = {}
    for entry in glossary_columns:
        column = getattr(entry, "physical_column", "")
        table = getattr(entry, "table_name", "")
        if not column or not table:
            continue
        index[(table.casefold(), column.casefold())] = bool(getattr(entry, "nullable", True))

    for observed in getattr(profile, "columns", ()) or ():
        if getattr(observed, "observed_nullable", False):
            index[(observed.table.casefold(), observed.column.casefold())] = True
    return index


def ldm_diagram(ldm: LDM, views: dict[str, Any] | None = None) -> Diagram:
    views = views if views is not None else load_views()
    spec = (views.get("models") or {}).get("ldm") or {}
    entity_spec = spec.get("entities") or {}
    display = views.get("logical_type_display") or {}

    cards: list[Card] = []
    for index, entity in enumerate(ldm.entities):
        config = entity_spec.get(entity.name) or {}
        header, body, border = _colors(views, config.get("color"))
        cards.append(
            Card(
                key=entity.name,
                title=entity.name,
                rows=[
                    Row(
                        label=_attr_suffix(attribute),
                        type_text=display.get(
                            attribute.logical_type.value, attribute.logical_type.value.lower()
                        ),
                        is_primary_key=attribute.is_primary_key,
                        is_foreign_key=attribute.is_foreign_key,
                    )
                    for attribute in entity.attributes
                ],
                header_fill=header,
                body_fill=body,
                border=border,
                grid=tuple(config.get("grid") or _auto_grid(index)),
            )
        )

    required = {
        (e.name, a.name): a.required for e in ldm.entities for a in e.attributes
    }
    edges = []
    for rel in ldm.relationships:
        optional = not required.get((rel.from_entity, rel.from_attribute or ""), True)
        self_loop = rel.from_entity == rel.to_entity
        # The reference logical model labels edges with the joining attribute
        # and annotates the two things a reader cannot otherwise see.
        label = rel.from_attribute or ""
        if self_loop:
            label = f"{label} (self-ref)"
        elif optional:
            label = f"{label} (nullable)"
        edges.append(
            Edge(
                source=rel.from_entity,
                target=rel.to_entity,
                label=label,
                source_row=rel.from_attribute,
                target_row=rel.to_attribute,
                source_optional=optional,
                self_loop=self_loop,
            )
        )

    return _laid_out(Diagram(title=spec.get("title", "Logical Data Model"), cards=cards, edges=edges))


def cdm_diagram(cdm: CDM, views: dict[str, Any] | None = None) -> Diagram:
    views = views if views is not None else load_views()
    spec = (views.get("models") or {}).get("cdm") or {}
    entity_spec = spec.get("entities") or {}

    cards: list[Card] = []
    for index, concept in enumerate(cdm.concepts):
        config = entity_spec.get(concept.name) or {}
        header, body, border = _colors(views, config.get("color"))
        cards.append(
            Card(
                key=concept.name,
                title=concept.name,
                rows=[Row(label=attribute) for attribute in concept.attributes],
                header_fill=header,
                body_fill=body,
                border=border,
                grid=tuple(config.get("grid") or _auto_grid(index)),
            )
        )

    edges = [
        Edge(
            source=rel.from_concept,
            target=rel.to_concept,
            label=f"{rel.label}  ({rel.cardinality})",
            self_loop=rel.from_concept == rel.to_concept,
        )
        for rel in cdm.relationships
    ]

    return _laid_out(Diagram(title=spec.get("title", "Conceptual Data Model"), cards=cards, edges=edges))


def odm_diagram(odm: dict[str, Any], views: dict[str, Any] | None = None) -> Diagram:
    views = views if views is not None else load_views()
    spec = (views.get("models") or {}).get("odm") or {}
    entity_spec = spec.get("entities") or {}

    classes = odm.get("classes", [])
    datatype_props = odm.get("datatype_properties", [])
    props_by_class: dict[str, list[dict]] = {}
    for dp in datatype_props:
        domain = dp.get("domain", "")
        props_by_class.setdefault(domain, []).append(dp)

    cards: list[Card] = []
    for index, cls in enumerate(classes):
        cls_id = cls.get("id", "")
        cls_name = cls.get("name", "")
        config = entity_spec.get(cls_name) or {}
        header, body, border = _colors(views, config.get("color") or "purple")

        c_props = props_by_class.get(cls_id, [])
        rows = [
            Row(
                label=dp["name"],
                type_text=dp.get("range", "").replace("xsd:", ""),
                is_primary_key=dp.get("is_primary_key", False),
            )
            for dp in c_props
        ]
        cards.append(
            Card(
                key=cls_name,
                title=cls_name,
                rows=rows,
                badge="owl:Class",
                header_fill=header,
                body_fill=body,
                border=border,
                grid=tuple(config.get("grid") or _auto_grid(index)),
            )
        )

    edges = [
        Edge(
            source=op.get("domain", "").replace(":", ""),
            target=op.get("range", "").replace(":", ""),
            label=op.get("predicate", ""),
            self_loop=op.get("domain", "").replace(":", "") == op.get("range", "").replace(":", ""),
        )
        for op in odm.get("object_properties", [])
    ]

    return _laid_out(Diagram(title=spec.get("title", "Ontology Data Model"), cards=cards, edges=edges))


def _select_columns(columns: Sequence[Any], wanted: Sequence[str] | None) -> list[Any]:
    """Apply the curated column subset, preserving the configured order."""
    if not wanted:
        return list(columns)
    by_name = {c.name.casefold(): c for c in columns}
    selected = [by_name[name.casefold()] for name in wanted if name.casefold() in by_name]
    missing = [name for name in wanted if name.casefold() not in by_name]
    if missing:
        logger.warning("Chart view lists columns not present in the model: %s", missing)
    return selected


def _key_suffix(column: Any) -> str:
    if column.is_primary_key and column.is_foreign_key:
        return f"{column.name} PK,FK"
    if column.is_primary_key:
        return f"{column.name} PK"
    if column.is_foreign_key:
        return f"{column.name} FK"
    return column.name


def _attr_suffix(attribute: Any) -> str:
    if attribute.is_primary_key and attribute.is_foreign_key:
        return f"{attribute.name} PK,FK"
    if attribute.is_primary_key:
        return f"{attribute.name} PK"
    if attribute.is_foreign_key:
        return f"{attribute.name} FK"
    return attribute.name


def _is_optional(
    rel: Any, pdm: PDM, optionality: dict[tuple[str, str], bool] | None = None
) -> bool:
    """Is the foreign key on the child side optional?

    Precedence: the glossary, then a declared REQUIRED mode, then the
    assumption that it is mandatory. Defaulting to mandatory is deliberate —
    with no NOT NULL anywhere in the DDL, defaulting the other way would paint
    every relationship as optional, which is both wrong and unhelpfully uniform.
    """
    entity = pdm.entity(rel.from_entity)
    if entity is None:
        return False
    column = entity.column(rel.from_column)
    if column is None or column.is_primary_key:
        return False

    if optionality:
        declared = optionality.get((rel.from_entity.casefold(), rel.from_column.casefold()))
        if declared is not None:
            return declared

    # No glossary entry: an explicitly REQUIRED column is mandatory, and so is
    # everything else, per the note above.
    return False


def _cardinality_label(
    rel: Any, pdm: PDM, optionality: dict[tuple[str, str], bool] | None = None
) -> str:
    if rel.type.value == "one-to-one":
        return "1 to 1"
    return "0 to many" if _is_optional(rel, pdm, optionality) else "1 to many"


def _auto_grid(index: int, per_column: int = 3) -> tuple[int, int]:
    return (index // per_column, index % per_column)


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def _laid_out(diagram: Diagram) -> Diagram:
    # A self-referencing relationship loops out to the left of its card and
    # carries a label there, so the left margin has to make room or the loop
    # renders off-canvas.
    self_loop_cards = {e.source.casefold() for e in diagram.edges if e.self_loop}
    self_loop_pad = 0.0
    if self_loop_cards:
        widest_label = max(
            (len(e.label) for e in diagram.edges if e.self_loop and e.label), default=0
        )
        self_loop_pad = SELF_LOOP_REACH + widest_label * 5.1 + 16

    for card in diagram.cards:
        longest_name = max((len(r.label) for r in card.rows), default=0)
        longest_type = max((len(r.type_text) for r in card.rows), default=0)
        title_width = len(card.title) * CHAR_WIDTH + CARD_PADDING * 2

        card.name_width = max(longest_name * CHAR_WIDTH + CARD_PADDING, MIN_CARD_WIDTH * 0.62)
        card.type_width = (
            max(longest_type * CHAR_WIDTH + CARD_PADDING * 0.7, TYPE_COLUMN_MIN)
            if longest_type
            else 0.0
        )
        if card.width < title_width:
            card.name_width += title_width - card.width

    columns: dict[int, list[Card]] = {}
    for card in diagram.cards:
        columns.setdefault(card.grid[0], []).append(card)

    column_widths = {
        index: max(c.width for c in cards) for index, cards in columns.items()
    }

    x_offsets: dict[int, float] = {}
    cursor = MARGIN + self_loop_pad
    for index in sorted(columns):
        x_offsets[index] = cursor
        cursor += column_widths[index] + COLUMN_GAP

    for index, cards in columns.items():
        cards.sort(key=lambda c: c.grid[1])
        y = MARGIN + TITLE_HEIGHT
        for card in cards:
            # Centre each card within its column so edges leave from tidy,
            # predictable ports rather than ragged left edges.
            card.x = x_offsets[index] + (column_widths[index] - card.width) / 2
            card.y = y
            y += card.height + ROW_GAP

    # Vertically centre each column against the tallest one.
    tallest = max(
        (
            sum(c.height for c in cards) + ROW_GAP * (len(cards) - 1)
            for cards in columns.values()
        ),
        default=0,
    )
    for cards in columns.values():
        span = sum(c.height for c in cards) + ROW_GAP * (len(cards) - 1)
        shift = (tallest - span) / 2
        for card in cards:
            card.y += shift

    return diagram


def diagram_size(diagram: Diagram) -> tuple[float, float]:
    if not diagram.cards:
        return (400, 200)
    width = max(c.x + c.width for c in diagram.cards) + MARGIN
    height = max(c.y + c.height for c in diagram.cards) + MARGIN
    return (width, height)


# ---------------------------------------------------------------------------
# SVG rendering
# ---------------------------------------------------------------------------


def render_svg(diagram: Diagram) -> str:
    width, height = diagram_size(diagram)
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="Helvetica, Arial, sans-serif">',
        f'<rect width="{width:.0f}" height="{height:.0f}" fill="#ffffff"/>',
        _title_tab(diagram.title),
        f'<rect x="{MARGIN - 18}" y="{MARGIN - 4}" '
        f'width="{width - 2 * MARGIN + 36:.0f}" height="{height - MARGIN - (MARGIN - 4):.0f}" '
        'fill="none" stroke="#d1d5db" stroke-width="1" rx="6"/>',
    ]

    # Edges first so cards paint over the ends of the lines.
    parts.extend(_render_edges(diagram))
    parts.extend(_render_card(card) for card in diagram.cards)
    parts.append("</svg>")
    return "\n".join(parts)


def _title_tab(title: str) -> str:
    width = len(title) * 6.2 + 22
    return (
        f'<g><rect x="10" y="8" width="{width:.0f}" height="20" rx="4" '
        'fill="#f3f4f6" stroke="#9ca3af" stroke-width="1"/>'
        f'<text x="{10 + width / 2:.0f}" y="22" font-size="11" fill="#374151" '
        f'text-anchor="middle">{html.escape(title)}</text></g>'
    )


def _render_card(card: Card) -> str:
    parts = [f'<g><rect x="{card.x:.1f}" y="{card.y:.1f}" width="{card.width:.1f}" '
             f'height="{card.height:.1f}" rx="4" fill="{card.body_fill}" '
             f'stroke="{card.border}" stroke-width="1.2"/>']

    parts.append(
        f'<path d="M{card.x:.1f},{card.y + HEADER_HEIGHT:.1f} '
        f'L{card.x:.1f},{card.y + 4:.1f} Q{card.x:.1f},{card.y:.1f} {card.x + 4:.1f},{card.y:.1f} '
        f'L{card.x + card.width - 4:.1f},{card.y:.1f} '
        f'Q{card.x + card.width:.1f},{card.y:.1f} {card.x + card.width:.1f},{card.y + 4:.1f} '
        f'L{card.x + card.width:.1f},{card.y + HEADER_HEIGHT:.1f} Z" '
        f'fill="{card.header_fill}" stroke="{card.border}" stroke-width="1.2"/>'
    )
    parts.append(
        f'<text x="{card.cx:.1f}" y="{card.y + 17:.1f}" font-size="11.5" font-weight="600" '
        f'fill="#111827" text-anchor="middle">{html.escape(card.title)}</text>'
    )

    for index, row in enumerate(card.rows):
        top = card.y + HEADER_HEIGHT + index * ROW_HEIGHT
        baseline = top + 13.5
        if index:
            parts.append(
                f'<line x1="{card.x:.1f}" y1="{top:.1f}" x2="{card.x + card.width:.1f}" '
                f'y2="{top:.1f}" stroke="{card.border}" stroke-width="0.5" opacity="0.45"/>'
            )
        weight = "600" if (row.is_primary_key or row.is_foreign_key) else "400"
        parts.append(
            f'<text x="{card.x + 8:.1f}" y="{baseline:.1f}" font-size="9.5" '
            f'font-weight="{weight}" fill="#1f2937">{html.escape(row.label)}</text>'
        )
        if row.type_text:
            parts.append(
                f'<text x="{card.x + card.name_width + 7:.1f}" y="{baseline:.1f}" '
                f'font-size="9.5" fill="#4b5563">{html.escape(row.type_text)}</text>'
            )

    if card.type_width:
        parts.append(
            f'<line x1="{card.x + card.name_width:.1f}" y1="{card.y + HEADER_HEIGHT:.1f}" '
            f'x2="{card.x + card.name_width:.1f}" y2="{card.y + card.height:.1f}" '
            f'stroke="{card.border}" stroke-width="0.7" opacity="0.6"/>'
        )

    parts.append("</g>")
    return "".join(parts)


def _render_edges(diagram: Diagram) -> list[str]:
    parts: list[str] = []
    side_usage: dict[tuple[str, str], int] = {}

    for index, edge in enumerate(diagram.edges):
        source = diagram.card(edge.source)
        target = diagram.card(edge.target)
        if source is None or target is None:
            logger.debug("Skipping edge with unknown endpoint: %s -> %s", edge.source, edge.target)
            continue

        if edge.self_loop:
            parts.append(_render_self_loop(source, edge))
            continue

        parts.append(_render_edge(source, target, edge, index, side_usage))
    return parts


def _port(card: Card, side: str, slot: int, total: int) -> tuple[float, float]:
    """A point on one side of a card, spread out when several edges share it."""
    fraction = (slot + 1) / (total + 1)
    if side == "left":
        return (card.x, card.y + card.height * fraction)
    if side == "right":
        return (card.x + card.width, card.y + card.height * fraction)
    if side == "top":
        return (card.x + card.width * fraction, card.y)
    return (card.x + card.width * fraction, card.y + card.height)


def _render_edge(
    source: Card,
    target: Card,
    edge: Edge,
    index: int,
    side_usage: dict[tuple[str, str], int],
) -> str:
    horizontal = target.grid[0] - source.grid[0]

    if horizontal > 0:
        source_side, target_side = "right", "left"
    elif horizontal < 0:
        source_side, target_side = "left", "right"
    else:
        source_side, target_side = ("bottom", "top") if target.cy > source.cy else ("top", "bottom")

    source_slot = side_usage.get((source.key, source_side), 0)
    side_usage[(source.key, source_side)] = source_slot + 1
    target_slot = side_usage.get((target.key, target_side), 0)
    side_usage[(target.key, target_side)] = target_slot + 1

    sx, sy = _port(source, source_side, source_slot, 4)
    tx, ty = _port(target, target_side, target_slot, 4)

    stub = 16
    if source_side in ("left", "right"):
        direction = 1 if source_side == "right" else -1
        sx_out = sx + stub * direction
        tx_in = tx - stub * (1 if target_side == "left" else -1)
        # Stagger the vertical channel per edge so parallel runs stay distinct.
        channel = (sx_out + tx_in) / 2 + ((index % 5) - 2) * 11
        path = f"M{sx:.1f},{sy:.1f} L{sx_out:.1f},{sy:.1f} L{channel:.1f},{sy:.1f} " \
               f"L{channel:.1f},{ty:.1f} L{tx_in:.1f},{ty:.1f} L{tx:.1f},{ty:.1f}"
        label_x, label_y = channel, (sy + ty) / 2 - 5
    else:
        direction = 1 if source_side == "bottom" else -1
        sy_out = sy + stub * direction
        ty_in = ty - stub * (1 if target_side == "top" else -1)
        channel = (sy_out + ty_in) / 2 + ((index % 5) - 2) * 11
        path = f"M{sx:.1f},{sy:.1f} L{sx:.1f},{sy_out:.1f} L{sx:.1f},{channel:.1f} " \
               f"L{tx:.1f},{channel:.1f} L{tx:.1f},{ty_in:.1f} L{tx:.1f},{ty:.1f}"
        label_x, label_y = (sx + tx) / 2, channel - 5

    parts = [
        f'<path d="{path}" fill="none" stroke="#4b5563" stroke-width="1.1"/>',
        _crowsfoot(sx, sy, source_side, optional=edge.source_optional),
        _single_bar(tx, ty, target_side),
    ]
    if edge.label:
        parts.append(_edge_label(label_x, label_y, edge.label))
    return "".join(parts)


def _render_self_loop(card: Card, edge: Edge) -> str:
    """A loop off the left edge, for a hierarchy pointing at its own table."""
    x = card.x
    y1 = card.y + card.height * 0.32
    y2 = card.y + card.height * 0.68
    out = x - SELF_LOOP_REACH
    parts = [
        f'<path d="M{x:.1f},{y1:.1f} L{out:.1f},{y1:.1f} L{out:.1f},{y2:.1f} L{x:.1f},{y2:.1f}" '
        'fill="none" stroke="#4b5563" stroke-width="1.1"/>',
        _crowsfoot(x, y1, "left", optional=True),
        _single_bar(x, y2, "left"),
    ]
    if edge.label:
        parts.append(_edge_label(out - 4, (y1 + y2) / 2, edge.label, anchor="end"))
    return "".join(parts)


def _crowsfoot(x: float, y: float, side: str, *, optional: bool) -> str:
    """The "many" end: a three-pronged fan, with a circle when optional."""
    length, spread = 11.0, 5.5
    if side == "right":
        tip_x, dx, dy = x + length, 1, 0
    elif side == "left":
        tip_x, dx, dy = x - length, -1, 0
    elif side == "bottom":
        tip_x, dx, dy = x, 0, 1
    else:
        tip_x, dx, dy = x, 0, -1

    if dx:
        end = x + length * dx
        lines = [
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{end:.1f}" y2="{y - spread:.1f}"',
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{end:.1f}" y2="{y + spread:.1f}"',
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{end:.1f}" y2="{y:.1f}"',
        ]
        marker_x, marker_y = x + (length + 5) * dx, y
    else:
        end = y + length * dy
        lines = [
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x - spread:.1f}" y2="{end:.1f}"',
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + spread:.1f}" y2="{end:.1f}"',
            f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x:.1f}" y2="{end:.1f}"',
        ]
        marker_x, marker_y = x, y + (length + 5) * dy

    svg = "".join(f'{line} stroke="#4b5563" stroke-width="1.1"/>' for line in lines)
    if optional:
        svg += (
            f'<circle cx="{marker_x:.1f}" cy="{marker_y:.1f}" r="3.2" fill="#ffffff" '
            'stroke="#4b5563" stroke-width="1.1"/>'
        )
    return svg


def _single_bar(x: float, y: float, side: str) -> str:
    """The "exactly one" end: a bar across the line."""
    offset, half = 9.0, 5.0
    if side in ("left", "right"):
        bx = x - offset if side == "left" else x + offset
        return (
            f'<line x1="{bx:.1f}" y1="{y - half:.1f}" x2="{bx:.1f}" y2="{y + half:.1f}" '
            'stroke="#4b5563" stroke-width="1.4"/>'
        )
    by = y - offset if side == "top" else y + offset
    return (
        f'<line x1="{x - half:.1f}" y1="{by:.1f}" x2="{x + half:.1f}" y2="{by:.1f}" '
        'stroke="#4b5563" stroke-width="1.4"/>'
    )


def _edge_label(x: float, y: float, text: str, anchor: str = "middle") -> str:
    width = len(text) * 5.1 + 8
    left = x - width / 2 if anchor == "middle" else x - width
    return (
        f'<g><rect x="{left:.1f}" y="{y - 8:.1f}" width="{width:.1f}" height="12.5" rx="2" '
        'fill="#ffffff" opacity="0.92"/>'
        f'<text x="{x:.1f}" y="{y + 1.5:.1f}" font-size="8.5" fill="#374151" '
        f'text-anchor="{anchor}">{html.escape(text)}</text></g>'
    )


# ---------------------------------------------------------------------------
# Mermaid
# ---------------------------------------------------------------------------

_MERMAID_CARDINALITY = {
    "one-to-many": "||--o{",
    "one-to-one": "||--||",
    "many-to-many": "}o--o{",
}


def to_mermaid(model: PDM | LDM | CDM) -> str:
    """Emit a Mermaid ``erDiagram``.

    Mermaid identifiers cannot contain spaces or punctuation, so names are
    sanitised; the original is kept as the display label where they differ.
    """
    lines = ["erDiagram"]

    if isinstance(model, CDM):
        for concept in model.concepts:
            lines.append(f"    {_mermaid_id(concept.name)} {{")
            for attribute in concept.attributes:
                lines.append(f"        string {_mermaid_id(attribute, lower=True)}")
            lines.append("    }")
        for rel in model.relationships:
            symbol = "||--o{" if rel.cardinality.upper().endswith("N") else "}o--o{"
            lines.append(
                f"    {_mermaid_id(rel.from_concept)} {symbol} "
                f"{_mermaid_id(rel.to_concept)} : \"{_mermaid_label(rel.label)}\""
            )
        return "\n".join(lines)

    entities = model.entities
    for entity in entities:
        lines.append(f"    {_mermaid_id(entity.name)} {{")
        members = getattr(entity, "columns", None) or getattr(entity, "attributes", [])
        for member in members:
            type_text = getattr(member, "data_type", None) or getattr(
                member, "logical_type"
            ).value
            key = "PK" if member.is_primary_key else ("FK" if member.is_foreign_key else "")
            suffix = f" {key}" if key else ""
            lines.append(
                f"        {_mermaid_type(type_text)} {_mermaid_id(member.name, lower=True)}{suffix}"
            )
        lines.append("    }")

    for rel in model.relationships:
        symbol = _MERMAID_CARDINALITY.get(rel.type.value, "||--o{")
        label = getattr(rel, "label", None) or getattr(rel, "from_column", "") or "relates"
        # Mermaid draws the "one" side first, so the parent leads.
        lines.append(
            f"    {_mermaid_id(rel.to_entity)} {symbol} {_mermaid_id(rel.from_entity)} : "
            f'"{_mermaid_label(label)}"'
        )
    return "\n".join(lines)


def _mermaid_id(name: str, *, lower: bool = False) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name).strip("_")
    cleaned = cleaned or "unnamed"
    return cleaned.lower() if lower else cleaned


def _mermaid_type(text: str) -> str:
    return "".join(ch for ch in str(text) if ch.isalnum() or ch == "_") or "string"


def _mermaid_label(text: str) -> str:
    return str(text).replace('"', "'")


def build_diagram(
    model: PDM | LDM | CDM | dict,
    views: dict[str, Any] | None = None,
    glossary_columns: Sequence[Any] = (),
    profile: Any = None,
) -> Diagram:
    if isinstance(model, PDM):
        return pdm_diagram(model, views, glossary_columns, profile)
    if isinstance(model, LDM):
        return ldm_diagram(model, views)
    if isinstance(model, CDM):
        return cdm_diagram(model, views)
    if isinstance(model, dict):
        return odm_diagram(model, views)
    return cdm_diagram(model, views)


def render(
    model: PDM | LDM | CDM | dict,
    views: dict[str, Any] | None = None,
    glossary_columns: Sequence[Any] = (),
    profile: Any = None,
) -> str:
    return render_svg(build_diagram(model, views, glossary_columns, profile))
