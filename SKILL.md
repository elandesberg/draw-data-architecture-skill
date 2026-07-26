---
name: draw-data-architecture
description: Create clear, deterministic data architecture, DAG, lineage, and field-mapping diagrams as high-resolution PNG, SVG, and editable Graphviz DOT. Use when an agent must visualize databases, systems, tables, models, APIs, queues, pipelines, joins, aggregation paths, filters, grouping dimensions, measures, or downstream dashboards—especially when the result must be pasted into Google Docs or reviewed for technical accuracy.
---

# Draw Data Architecture

Turn data-system descriptions into restrained, traceable diagrams. Author a JSON specification and render it with the bundled script; do not use freehand or generative-image tools for technical diagrams.

## Follow this workflow

### 1. Establish the facts

Capture the intended audience and the question the diagram must answer. Inventory:

- systems and ownership boundaries;
- tables, models, pipelines, services, and outputs;
- flow direction and pipeline cadence;
- table grain;
- exact join fields and cardinality;
- grouping fields, slice dimensions, filters, and measures;
- assumptions or unresolved relationships.

Never silently invent a field, join, cardinality, or transformation. Ask when a missing fact changes the design. Otherwise mark it `TBD` or set an edge's `status` to `assumed`, then state the assumption in `notes`.

### 2. Choose the diagram views

Use the smallest view that answers the question:

- **Architecture overview:** Show system boundaries and major components. Omit fields. Target at most 12 nodes.
- **Table lineage:** Show upstream/downstream tables and transformations. Include grain and only pivotal fields. Target at most 8 table-like nodes.
- **Field and join map:** Show exact join, group, filter, slice, time, and measure fields. Target at most 6 table-like nodes and 30 visible fields.

If the request mixes system architecture with field-level logic, create at least two numbered diagrams: `01-architecture-overview` and `02-field-lineage`. Do not solve density by shrinking the text.

### 3. Author a JSON specification

Read [references/spec-format.md](references/spec-format.md) for the exact schema, supported kinds, and endpoint syntax.

Copy one of these starting points:

- [assets/starter-architecture-overview.json](assets/starter-architecture-overview.json) for systems and pipelines.
- [assets/starter-field-lineage.json](assets/starter-field-lineage.json) for joins, slices, and aggregations.

Apply these semantics consistently:

| Meaning | Field tag or edge kind |
| --- | --- |
| Primary/foreign/join key | `PK`, `FK`, `JOIN` |
| Dimension available for slicing | `SLICE` |
| Aggregation grouping key | `GROUP` |
| Filter predicate input | `FILTER` |
| Time axis or window | `TIME` |
| Numeric value being aggregated | `MEASURE` |
| Field-to-field equality | `join` edge |
| Rollup or derived measure | `aggregate` edge |

Point every arrow from producer to consumer. Label flow edges with a verb or cadence and join edges with the key/cardinality. Use clusters for actual system boundaries, not decorative grouping.

### 4. Render deterministically

Run from this skill directory:

```bash
dot -V
python3 scripts/render_diagram.py assets/starter-field-lineage.json \
  --output-dir /path/to/output \
  --name 02-field-lineage
```

The renderer always writes editable `.dot`; by default it also writes vector `.svg` and a white-background, 200-DPI `.png`.

If `dot` is unavailable, request permission before installing Graphviz. Do not replace the renderer with an improvised drawing tool.

### 5. Inspect and revise

Open the PNG with the available image-viewing tool. Iterate until all checks pass:

- Read every label at normal viewing size.
- Verify source-to-consumer direction and system boundaries.
- Trace each join and aggregation back to exact fields.
- Confirm that labels do not collide with nodes or other labels.
- Confirm that no edge appears to terminate at the wrong field.
- Split the view if it exceeds the renderer's density warnings.
- Remove decorative details that do not answer the diagram's question.

Use `--force` only when intentionally replacing a previously generated set of artifacts.

Also run validation without rendering when editing a specification:

```bash
python3 scripts/render_diagram.py diagram.json --validate-only
```

### 6. Deliver all useful artifacts

Provide:

1. the high-resolution PNG for direct copy/paste into Google Docs;
2. the SVG for vector reuse;
3. the JSON specification and DOT source for later edits.

Lead with the PNG. State any assumptions in the accompanying text. Tell the user to open the PNG and copy it into Google Docs; use Insert → Image if clipboard behavior strips resolution.
