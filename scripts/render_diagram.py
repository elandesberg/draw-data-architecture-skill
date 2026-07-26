#!/usr/bin/env python3
"""Render a declarative data-architecture specification with Graphviz."""

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
DATA_KINDS = {"table", "view", "model"}
NODE_KINDS = {
    "database",
    "table",
    "view",
    "model",
    "pipeline",
    "api",
    "queue",
    "file",
    "service",
    "dashboard",
    "output",
    "component",
}
EDGE_KINDS = {
    "flow",
    "join",
    "aggregate",
    "filter",
    "lookup",
    "dependency",
    "write",
}

GROUP_PALETTE = [
    "#4F46E5",
    "#0F766E",
    "#0369A1",
    "#B45309",
    "#7C3AED",
    "#BE123C",
]

NODE_COLORS = {
    "database": "#0F766E",
    "table": "#334155",
    "view": "#0F766E",
    "model": "#4F46E5",
    "pipeline": "#0369A1",
    "api": "#0284C7",
    "queue": "#BE123C",
    "file": "#475569",
    "service": "#0F766E",
    "dashboard": "#B45309",
    "output": "#7C3AED",
    "component": "#334155",
}

EDGE_STYLES = {
    "flow": {
        "color": "#64748B",
        "fontcolor": "#475569",
        "style": "solid",
        "penwidth": "1.5",
    },
    "join": {
        "color": "#2563EB",
        "fontcolor": "#1D4ED8",
        "style": "solid",
        "penwidth": "2.2",
    },
    "aggregate": {
        "color": "#7C3AED",
        "fontcolor": "#6D28D9",
        "style": "bold",
        "penwidth": "2.2",
    },
    "filter": {
        "color": "#D97706",
        "fontcolor": "#B45309",
        "style": "dashed",
        "penwidth": "1.8",
    },
    "lookup": {
        "color": "#0F766E",
        "fontcolor": "#0F766E",
        "style": "dashed",
        "penwidth": "1.8",
    },
    "dependency": {
        "color": "#64748B",
        "fontcolor": "#475569",
        "style": "dotted",
        "penwidth": "1.5",
    },
    "write": {
        "color": "#BE123C",
        "fontcolor": "#9F1239",
        "style": "solid",
        "penwidth": "2.0",
    },
}

ROLE_COLORS = {
    "key": ("#DBEAFE", "#1D4ED8"),
    "dimension": ("#CCFBF1", "#0F766E"),
    "measure": ("#EDE9FE", "#6D28D9"),
    "filter": ("#FEF3C7", "#B45309"),
    "sensitive": ("#FFE4E6", "#BE123C"),
    "tbd": ("#FEE2E2", "#B91C1C"),
    "default": ("#E2E8F0", "#475569"),
}


class DiagramError(ValueError):
    """Raised when a diagram specification is invalid."""


def quote_dot(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def escape_html(value: Any) -> str:
    return html.escape(str(value), quote=True)


def wrap_html(value: Any, width: int = 42) -> str:
    raw_lines: List[str] = []
    for source_line in str(value).splitlines() or [""]:
        wrapped = textwrap.wrap(
            source_line,
            width=width,
            break_long_words=False,
            break_on_hyphens=False,
        )
        raw_lines.extend(wrapped or [""])
    return '<BR ALIGN="LEFT"/>'.join(escape_html(line) for line in raw_lines)


def require_identifier(value: Any, context: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise DiagramError(
            "{} must start with a letter and contain only letters, digits, '_' or '-'".format(
                context
            )
        )
    if "." in value:
        raise DiagramError("{} must not contain '.'".format(context))
    return value


def require_hex(value: Any, context: str) -> str:
    if not isinstance(value, str) or not HEX_RE.fullmatch(value):
        raise DiagramError("{} must be a six-digit hex color".format(context))
    return value.upper()


def mix_with_white(color: str, white_fraction: float = 0.90) -> str:
    color = require_hex(color, "color")
    red = int(color[1:3], 16)
    green = int(color[3:5], 16)
    blue = int(color[5:7], 16)
    values = [
        round(channel + (255 - channel) * white_fraction)
        for channel in (red, green, blue)
    ]
    return "#{:02X}{:02X}{:02X}".format(*values)


def load_spec(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError:
        raise DiagramError("specification not found: {}".format(path))
    except json.JSONDecodeError as exc:
        raise DiagramError(
            "invalid JSON at line {}, column {}: {}".format(
                exc.lineno, exc.colno, exc.msg
            )
        )
    if not isinstance(value, dict):
        raise DiagramError("the JSON root must be an object")
    return value


def require_list(spec: Dict[str, Any], key: str) -> List[Any]:
    value = spec.get(key, [])
    if not isinstance(value, list):
        raise DiagramError("'{}' must be an array".format(key))
    return value


def endpoint_parts(
    reference: Any,
    node_fields: Dict[str, set],
    context: str,
) -> Tuple[str, Optional[str]]:
    if not isinstance(reference, str) or not reference:
        raise DiagramError("{} must be a non-empty endpoint string".format(context))
    if reference in node_fields:
        return reference, None
    if "." not in reference:
        raise DiagramError("{} references unknown node '{}'".format(context, reference))
    node_id, field_id = reference.split(".", 1)
    if node_id not in node_fields:
        raise DiagramError("{} references unknown node '{}'".format(context, node_id))
    if field_id not in node_fields[node_id]:
        raise DiagramError(
            "{} references unknown field '{}.{}'".format(context, node_id, field_id)
        )
    return node_id, field_id


def validate_spec(spec: Dict[str, Any]) -> List[str]:
    warnings: List[str] = []
    title = spec.get("title")
    if not isinstance(title, str) or not title.strip():
        raise DiagramError("'title' must be a non-empty string")

    direction = spec.get("direction", "LR")
    if direction not in {"LR", "TB"}:
        raise DiagramError("'direction' must be 'LR' or 'TB'")

    routing = spec.get("routing", "ortho")
    if routing not in {"ortho", "polyline", "spline"}:
        raise DiagramError("'routing' must be 'ortho', 'polyline', or 'spline'")

    groups = require_list(spec, "groups")
    group_ids = set()
    for index, group in enumerate(groups):
        context = "groups[{}]".format(index)
        if not isinstance(group, dict):
            raise DiagramError("{} must be an object".format(context))
        group_id = require_identifier(group.get("id"), "{}.id".format(context))
        if group_id in group_ids:
            raise DiagramError("duplicate group id '{}'".format(group_id))
        group_ids.add(group_id)
        if not isinstance(group.get("label"), str) or not group["label"].strip():
            raise DiagramError("{}.label must be a non-empty string".format(context))
        for color_key in ("color", "fill"):
            if color_key in group:
                require_hex(group[color_key], "{}.{}".format(context, color_key))

    nodes = require_list(spec, "nodes")
    if not nodes:
        raise DiagramError("'nodes' must contain at least one node")
    node_fields: Dict[str, set] = {}
    for index, node in enumerate(nodes):
        context = "nodes[{}]".format(index)
        if not isinstance(node, dict):
            raise DiagramError("{} must be an object".format(context))
        node_id = require_identifier(node.get("id"), "{}.id".format(context))
        if node_id in node_fields:
            raise DiagramError("duplicate node id '{}'".format(node_id))
        if not isinstance(node.get("label"), str) or not node["label"].strip():
            raise DiagramError("{}.label must be a non-empty string".format(context))
        kind = node.get("kind", "component")
        if kind not in NODE_KINDS:
            raise DiagramError(
                "{}.kind must be one of {}".format(context, ", ".join(sorted(NODE_KINDS)))
            )
        group_id = node.get("group")
        if group_id is not None and group_id not in group_ids:
            raise DiagramError(
                "{} references unknown group '{}'".format(context, group_id)
            )
        if "color" in node:
            require_hex(node["color"], "{}.color".format(context))
        details = node.get("details", [])
        if not isinstance(details, list) or not all(
            isinstance(item, str) for item in details
        ):
            raise DiagramError("{}.details must be an array of strings".format(context))

        fields = node.get("fields", [])
        if not isinstance(fields, list):
            raise DiagramError("{}.fields must be an array".format(context))
        if fields and kind not in DATA_KINDS:
            raise DiagramError(
                "{} has fields but kind '{}' cannot render fields".format(context, kind)
            )
        field_ids = set()
        for field_index, field in enumerate(fields):
            field_context = "{}.fields[{}]".format(context, field_index)
            if not isinstance(field, dict):
                raise DiagramError("{} must be an object".format(field_context))
            field_id = require_identifier(
                field.get("id"), "{}.id".format(field_context)
            )
            if field_id in field_ids:
                raise DiagramError(
                    "duplicate field id '{}.{}'".format(node_id, field_id)
                )
            field_ids.add(field_id)
            if not isinstance(field.get("name"), str) or not field["name"].strip():
                raise DiagramError(
                    "{}.name must be a non-empty string".format(field_context)
                )
            tags = field.get("tags", [])
            if not isinstance(tags, list) or not all(
                isinstance(tag, str) and tag.strip() for tag in tags
            ):
                raise DiagramError(
                    "{}.tags must be an array of non-empty strings".format(field_context)
                )
        node_fields[node_id] = field_ids
        if len(fields) > 10:
            warnings.append(
                "{} shows {} fields; keep only fields needed to explain the diagram".format(
                    node_id, len(fields)
                )
            )
        if fields and kind in DATA_KINDS and not node.get("grain"):
            warnings.append(
                "{} shows fields but has no grain; add grain when it is known".format(
                    node_id
                )
            )

    edges = require_list(spec, "edges")
    connected_nodes = set()
    for index, edge in enumerate(edges):
        context = "edges[{}]".format(index)
        if not isinstance(edge, dict):
            raise DiagramError("{} must be an object".format(context))
        kind = edge.get("kind", "flow")
        if kind not in EDGE_KINDS:
            raise DiagramError(
                "{}.kind must be one of {}".format(context, ", ".join(sorted(EDGE_KINDS)))
            )
        source_node, source_field = endpoint_parts(
            edge.get("from"), node_fields, "{}.from".format(context)
        )
        target_node, target_field = endpoint_parts(
            edge.get("to"), node_fields, "{}.to".format(context)
        )
        connected_nodes.update((source_node, target_node))
        if source_node == target_node and source_field == target_field:
            raise DiagramError("{} connects an endpoint to itself".format(context))
        status = edge.get("status", "confirmed")
        if status not in {"confirmed", "assumed", "tbd"}:
            raise DiagramError(
                "{}.status must be 'confirmed', 'assumed', or 'tbd'".format(context)
            )
        if "constraint" in edge and not isinstance(edge["constraint"], bool):
            raise DiagramError("{}.constraint must be true or false".format(context))
        if kind == "join" and (source_field is None or target_field is None):
            warnings.append(
                "{} is a join without two field endpoints".format(context)
            )
        if kind in {"join", "aggregate", "filter"} and not edge.get("label"):
            warnings.append("{} should have a concise label".format(context))

    notes = spec.get("notes", [])
    if not isinstance(notes, list) or not all(isinstance(note, str) for note in notes):
        raise DiagramError("'notes' must be an array of strings")
    if "show_legend" in spec and not isinstance(spec["show_legend"], bool):
        raise DiagramError("'show_legend' must be true or false")
    if "show_notes" in spec and not isinstance(spec["show_notes"], bool):
        raise DiagramError("'show_notes' must be true or false")

    isolated = [node_id for node_id in node_fields if node_id not in connected_nodes]
    if len(node_fields) > 1 and isolated:
        warnings.append("isolated nodes: {}".format(", ".join(isolated)))

    field_count = sum(len(fields) for fields in node_fields.values())
    if len(nodes) > 14:
        warnings.append(
            "diagram has {} nodes; split it into overview and detail views".format(
                len(nodes)
            )
        )
    if field_count > 40:
        warnings.append(
            "diagram shows {} fields; create a focused field-level view".format(field_count)
        )
    if len(edges) > 24:
        warnings.append(
            "diagram has {} edges; split it or remove nonessential relationships".format(
                len(edges)
            )
        )
    return warnings


def field_role_style(tags: Sequence[str]) -> Tuple[str, str]:
    normalized = {tag.upper() for tag in tags}
    if "TBD" in normalized:
        return ROLE_COLORS["tbd"]
    if normalized.intersection({"PK", "FK", "JOIN", "KEY"}):
        return ROLE_COLORS["key"]
    if normalized.intersection({"MEASURE", "AGG", "METRIC"}):
        return ROLE_COLORS["measure"]
    if normalized.intersection({"FILTER"}):
        return ROLE_COLORS["filter"]
    if normalized.intersection({"PII", "SENSITIVE"}):
        return ROLE_COLORS["sensitive"]
    if normalized.intersection({"SLICE", "GROUP", "DIMENSION", "TIME"}):
        return ROLE_COLORS["dimension"]
    return ROLE_COLORS["default"]


def html_graph_label(spec: Dict[str, Any]) -> str:
    rows = [
        '<TR><TD ALIGN="LEFT"><FONT FACE="Helvetica" POINT-SIZE="22" '
        'COLOR="#0F172A"><B>{}</B></FONT></TD></TR>'.format(
            escape_html(spec["title"])
        )
    ]
    subtitle = spec.get("subtitle")
    if subtitle:
        rows.append(
            '<TR><TD ALIGN="LEFT"><FONT FACE="Helvetica" POINT-SIZE="11" '
            'COLOR="#64748B">{}</FONT></TD></TR>'.format(wrap_html(subtitle, 90))
        )
    return (
        '<<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="2">'
        + "".join(rows)
        + "</TABLE>>"
    )


def html_data_node(node: Dict[str, Any]) -> str:
    accent = require_hex(
        node.get("color", NODE_COLORS[node.get("kind", "table")]), "node color"
    )
    rows = [
        '<TR><TD COLSPAN="3" ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="8">'
        '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#E2E8F0">{}</FONT>'
        '<BR ALIGN="LEFT"/><FONT FACE="Helvetica" POINT-SIZE="12" '
        'COLOR="#FFFFFF"><B>{}</B></FONT>{}</TD></TR>'.format(
            accent,
            escape_html(node.get("kind", "table").upper()),
            escape_html(node["label"]),
            (
                '<BR ALIGN="LEFT"/><FONT FACE="Helvetica" POINT-SIZE="9" '
                'COLOR="#E2E8F0">{}</FONT>'.format(
                    wrap_html(node["subtitle"], 48)
                )
                if node.get("subtitle")
                else ""
            ),
        )
    ]
    if node.get("description"):
        rows.append(
            '<TR><TD COLSPAN="3" ALIGN="LEFT" BGCOLOR="#FFFFFF" CELLPADDING="7">'
            '<FONT FACE="Helvetica" POINT-SIZE="9" COLOR="#475569">{}</FONT>'
            "</TD></TR>".format(wrap_html(node["description"], 48))
        )
    if node.get("grain"):
        rows.append(
            '<TR><TD COLSPAN="3" ALIGN="LEFT" BGCOLOR="#F1F5F9" CELLPADDING="6">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#64748B"><B>GRAIN</B>  '
            "{}</FONT></TD></TR>".format(wrap_html(node["grain"], 48))
        )
    fields = node.get("fields", [])
    if fields:
        rows.append(
            '<TR><TD ALIGN="LEFT" BGCOLOR="#E2E8F0" CELLPADDING="5">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#475569"><B>FIELD</B></FONT></TD>'
            '<TD ALIGN="LEFT" BGCOLOR="#E2E8F0" CELLPADDING="5">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#475569"><B>TYPE</B></FONT></TD>'
            '<TD ALIGN="LEFT" BGCOLOR="#E2E8F0" CELLPADDING="5">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#475569"><B>ROLE</B></FONT></TD></TR>'
        )
    for index, field in enumerate(fields):
        background = "#FFFFFF" if index % 2 == 0 else "#F8FAFC"
        tags = field.get("tags", [])
        role_background, role_color = field_role_style(tags)
        field_content = (
            '<FONT FACE="Helvetica" POINT-SIZE="10" COLOR="#0F172A"><B>{}</B></FONT>'.format(
                escape_html(field["name"])
            )
        )
        if field.get("description"):
            field_content += (
                '<BR ALIGN="LEFT"/><FONT FACE="Helvetica" POINT-SIZE="8" '
                'COLOR="#64748B">{}</FONT>'.format(
                    wrap_html(field["description"], 28)
                )
            )
        rows.append(
            '<TR><TD PORT="{}" WIDTH="165" ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="6">{}</TD>'
            '<TD WIDTH="78" ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="6">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#64748B">{}</FONT></TD>'
            '<TD WIDTH="90" ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="6">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="{}"><B>{}</B></FONT>'
            "</TD></TR>".format(
                field["id"],
                background,
                field_content,
                background,
                escape_html(field.get("type", "")),
                role_background if tags else background,
                role_color,
                escape_html(" · ".join(tags)),
            )
        )
    return (
        '<<TABLE BORDER="1" COLOR="#CBD5E1" CELLBORDER="0" CELLSPACING="0" '
        'CELLPADDING="0" BGCOLOR="#FFFFFF">'
        + "".join(rows)
        + "</TABLE>>"
    )


def html_card_node(node: Dict[str, Any]) -> str:
    kind = node.get("kind", "component")
    accent = require_hex(node.get("color", NODE_COLORS[kind]), "node color")
    rows = [
        '<TR><TD ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="8">'
        '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#E2E8F0">{}</FONT>'
        '<BR ALIGN="LEFT"/><FONT FACE="Helvetica" POINT-SIZE="12" '
        'COLOR="#FFFFFF"><B>{}</B></FONT>{}</TD></TR>'.format(
            accent,
            escape_html(kind.upper()),
            escape_html(node["label"]),
            (
                '<BR ALIGN="LEFT"/><FONT FACE="Helvetica" POINT-SIZE="9" '
                'COLOR="#E2E8F0">{}</FONT>'.format(
                    wrap_html(node["subtitle"], 34)
                )
                if node.get("subtitle")
                else ""
            ),
        )
    ]
    if node.get("description"):
        rows.append(
            '<TR><TD WIDTH="220" ALIGN="LEFT" BGCOLOR="#FFFFFF" CELLPADDING="8">'
            '<FONT FACE="Helvetica" POINT-SIZE="9" COLOR="#475569">{}</FONT>'
            "</TD></TR>".format(wrap_html(node["description"], 34))
        )
    if node.get("grain"):
        rows.append(
            '<TR><TD WIDTH="220" ALIGN="LEFT" BGCOLOR="#F1F5F9" CELLPADDING="6">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#64748B"><B>GRAIN</B>  '
            "{}</FONT></TD></TR>".format(wrap_html(node["grain"], 34))
        )
    details = node.get("details", [])
    if details:
        detail_lines = [
            "• {}".format(item) for item in details
        ]
        rows.append(
            '<TR><TD WIDTH="220" ALIGN="LEFT" BGCOLOR="#F8FAFC" CELLPADDING="8">'
            '<FONT FACE="Helvetica" POINT-SIZE="9" COLOR="#475569">{}</FONT>'
            "</TD></TR>".format(
                '<BR ALIGN="LEFT"/>'.join(wrap_html(item, 34) for item in detail_lines)
            )
        )
    return (
        '<<TABLE BORDER="1" COLOR="#CBD5E1" CELLBORDER="0" CELLSPACING="0" '
        'CELLPADDING="0" BGCOLOR="#FFFFFF">'
        + "".join(rows)
        + "</TABLE>>"
    )


def node_statement(node: Dict[str, Any]) -> str:
    use_data_table = node.get("kind", "component") in DATA_KINDS and bool(
        node.get("fields")
    )
    label = html_data_node(node) if use_data_table else html_card_node(node)
    return "{} [shape=plain, margin=0, label={}];".format(
        quote_dot(node["id"]), label
    )


def group_statement(
    group: Dict[str, Any],
    nodes: Iterable[Dict[str, Any]],
    palette_index: int,
) -> List[str]:
    color = require_hex(
        group.get("color", GROUP_PALETTE[palette_index % len(GROUP_PALETTE)]),
        "group color",
    )
    fill = require_hex(group.get("fill", mix_with_white(color)), "group fill")
    description = group.get("description")
    label = (
        '<<FONT FACE="Helvetica" POINT-SIZE="12" COLOR="{}"><B>{}</B></FONT>{}>'.format(
            color,
            escape_html(group["label"]),
            (
                '<BR/><FONT FACE="Helvetica" POINT-SIZE="9" COLOR="#64748B">{}</FONT>'.format(
                    wrap_html(description, 50)
                )
                if description
                else ""
            ),
        )
    )
    lines = [
        'subgraph "cluster_{}" {{'.format(group["id"]),
        "  graph [label={}, labelloc=t, labeljust=l, color={}, fillcolor={}, "
        'fontname="Helvetica", fontsize=11, style="rounded,filled", '
        "penwidth=1.2, margin=18];".format(
            label, quote_dot(color), quote_dot(fill)
        ),
    ]
    for node in nodes:
        lines.append("  " + node_statement(node))
    lines.append("}")
    return lines


def dot_endpoint(
    reference: str,
    node_fields: Dict[str, set],
    direction: str,
    is_source: bool,
) -> str:
    node_id, field_id = endpoint_parts(reference, node_fields, "edge endpoint")
    if field_id is None:
        return quote_dot(node_id)
    compass = ("e" if is_source else "w") if direction == "LR" else (
        "s" if is_source else "n"
    )
    return "{}:{}:{}".format(quote_dot(node_id), quote_dot(field_id), compass)


def edge_statement(
    edge: Dict[str, Any],
    node_fields: Dict[str, set],
    direction: str,
    routing: str,
) -> str:
    kind = edge.get("kind", "flow")
    style = dict(EDGE_STYLES[kind])
    status = edge.get("status", "confirmed")
    label_parts = []
    if edge.get("label"):
        label_parts.append(str(edge["label"]))
    if edge.get("cardinality"):
        label_parts.append(str(edge["cardinality"]))
    if status != "confirmed":
        label_parts.append(status.upper())
        style.update(
            {
                "color": "#DC2626",
                "fontcolor": "#B91C1C",
                "style": "dashed",
                "penwidth": "2.0",
            }
        )
    attributes = [
        "color={}".format(quote_dot(style["color"])),
        "fontcolor={}".format(quote_dot(style["fontcolor"])),
        "style={}".format(quote_dot(style["style"])),
        "penwidth={}".format(style["penwidth"]),
        'fontname="Helvetica"',
        "fontsize=9",
        "arrowsize=0.75",
        'arrowhead="normal"',
    ]
    if label_parts:
        label_attribute = "xlabel" if routing == "ortho" else "label"
        attributes.append(
            "{}={}".format(
                label_attribute, quote_dot(" · ".join(label_parts))
            )
        )
    if edge.get("constraint") is False:
        attributes.append("constraint=false")
    source = dot_endpoint(edge["from"], node_fields, direction, True)
    target = dot_endpoint(edge["to"], node_fields, direction, False)
    return "{} -> {} [{}];".format(source, target, ", ".join(attributes))


def html_aux_node(title: str, lines: Sequence[str], accent: str) -> str:
    rows = [
        '<TR><TD ALIGN="LEFT" BGCOLOR="{}" CELLPADDING="6">'
        '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#FFFFFF"><B>{}</B></FONT>'
        "</TD></TR>".format(accent, escape_html(title))
    ]
    for line in lines:
        rows.append(
            '<TR><TD WIDTH="360" ALIGN="LEFT" BGCOLOR="#FFFFFF" CELLPADDING="6">'
            '<FONT FACE="Helvetica" POINT-SIZE="8" COLOR="#475569">{}</FONT>'
            "</TD></TR>".format(wrap_html(line, 58))
        )
    return (
        '<<TABLE BORDER="1" COLOR="#CBD5E1" CELLBORDER="0" CELLSPACING="0" '
        'CELLPADDING="0" BGCOLOR="#FFFFFF">'
        + "".join(rows)
        + "</TABLE>>"
    )


def build_dot(spec: Dict[str, Any]) -> str:
    direction = spec.get("direction", "LR")
    routing = spec.get("routing", "ortho")
    nodes = require_list(spec, "nodes")
    groups = require_list(spec, "groups")
    node_fields = {
        node["id"]: {field["id"] for field in node.get("fields", [])}
        for node in nodes
    }
    nodes_by_group: Dict[str, List[Dict[str, Any]]] = {
        group["id"]: [] for group in groups
    }
    ungrouped = []
    for node in nodes:
        group_id = node.get("group")
        if group_id is None:
            ungrouped.append(node)
        else:
            nodes_by_group[group_id].append(node)

    lines = [
        "digraph data_architecture {",
        "  graph [rankdir={}, splines={}, bgcolor=\"#FFFFFF\", pad=0.30, "
        "nodesep=0.45, ranksep=0.60, compound=true, newrank=true, "
        "outputorder=edgesfirst, fontname=\"Helvetica\", labelloc=t, "
        "label={}];".format(direction, routing, html_graph_label(spec)),
        '  node [fontname="Helvetica", fontsize=10, fontcolor="#0F172A"];',
        '  edge [fontname="Helvetica", fontsize=9, color="#64748B", '
        'fontcolor="#475569"];',
    ]

    for index, group in enumerate(groups):
        for line in group_statement(
            group, nodes_by_group[group["id"]], index
        ):
            lines.append("  " + line)
    for node in ungrouped:
        lines.append("  " + node_statement(node))
    for edge in require_list(spec, "edges"):
        lines.append(
            "  " + edge_statement(edge, node_fields, direction, routing)
        )

    auxiliary_ids = []
    if spec.get("show_legend", False):
        legend_lines = [
            "Blue: join/key  ·  Purple: aggregate/measure",
            "Teal: slice/group/time  ·  Amber: filter",
            "Solid gray: flow  ·  Dashed red: assumed or TBD",
        ]
        lines.append(
            '  "_legend" [shape=plain, margin=0, label={}];'.format(
                html_aux_node("LEGEND", legend_lines, "#334155")
            )
        )
        auxiliary_ids.append('"_legend"')
    notes = spec.get("notes", []) if spec.get("show_notes", False) else []
    if notes:
        lines.append(
            '  "_notes" [shape=plain, margin=0, label={}];'.format(
                html_aux_node("NOTES", notes, "#475569")
            )
        )
        auxiliary_ids.append('"_notes"')
    if auxiliary_ids:
        lines.append(
            "  {{ rank=sink; {}; }}".format("; ".join(auxiliary_ids))
        )
        if len(auxiliary_ids) > 1:
            lines.append(
                "  {} -> {} [style=invis, weight=0];".format(
                    auxiliary_ids[0], auxiliary_ids[1]
                )
            )
    lines.append("}")
    return "\n".join(lines) + "\n"


def safe_output_name(value: str) -> str:
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise DiagramError("--name must be a filename stem, not a path")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")
    if not cleaned:
        raise DiagramError("--name does not contain a usable filename character")
    return cleaned


def run_graphviz(dot_executable: str, dot_path: Path, output_path: Path, dpi: int) -> None:
    output_format = output_path.suffix.lstrip(".")
    command = [
        dot_executable,
        "-Kdot",
        "-T{}".format(output_format),
    ]
    if output_format == "png":
        command.append("-Gdpi={}".format(dpi))
    command.extend(["-o", str(output_path), str(dot_path)])
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if result.stderr.strip():
        print(result.stderr.strip(), file=sys.stderr)
    if result.returncode != 0:
        raise DiagramError(
            "Graphviz failed while rendering {} (exit {})".format(
                output_format, result.returncode
            )
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Render a data architecture JSON specification to DOT, SVG, and PNG."
        )
    )
    parser.add_argument("spec", type=Path, help="Path to the JSON specification")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path.cwd(),
        help="Destination directory (default: current directory)",
    )
    parser.add_argument(
        "--name",
        help="Output filename stem (default: specification filename stem)",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=200,
        help="PNG resolution between 96 and 400 DPI (default: 200)",
    )
    parser.add_argument(
        "--dot-only",
        action="store_true",
        help="Write DOT but do not invoke Graphviz",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate the JSON without writing output",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace existing generated files with the same name",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not 96 <= args.dpi <= 400:
            raise DiagramError("--dpi must be between 96 and 400")
        spec = load_spec(args.spec)
        warnings = validate_spec(spec)
        for warning in warnings:
            print("Warning: {}".format(warning), file=sys.stderr)
        if args.validate_only:
            print("Valid: {}".format(args.spec))
            return 0

        output_name = safe_output_name(args.name or args.spec.stem)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        dot_path = args.output_dir / "{}.dot".format(output_name)
        planned_outputs = [dot_path]
        if not args.dot_only:
            planned_outputs.extend(
                args.output_dir / "{}{}".format(output_name, suffix)
                for suffix in (".svg", ".png")
            )
        existing_outputs = [path for path in planned_outputs if path.exists()]
        if existing_outputs and not args.force:
            raise DiagramError(
                "output already exists: {}. Use a new --name or pass --force "
                "to replace generated artifacts.".format(
                    ", ".join(str(path) for path in existing_outputs)
                )
            )
        dot_path.write_text(build_dot(spec), encoding="utf-8")
        outputs = [dot_path]

        if not args.dot_only:
            dot_executable = shutil.which("dot")
            if dot_executable is None:
                raise DiagramError(
                    "Graphviz executable 'dot' was not found. Install Graphviz "
                    "(macOS: brew install graphviz; Debian/Ubuntu: apt-get install "
                    "graphviz), then rerun. The DOT source was still written to {}.".format(
                        dot_path
                    )
                )
            for suffix in (".svg", ".png"):
                output_path = args.output_dir / "{}{}".format(output_name, suffix)
                run_graphviz(
                    dot_executable, dot_path, output_path, args.dpi
                )
                outputs.append(output_path)

        print("Rendered:")
        for output in outputs:
            print("  {}".format(output.resolve()))
        return 0
    except DiagramError as exc:
        print("Error: {}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
