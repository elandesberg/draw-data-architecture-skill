# Diagram specification

Use UTF-8 JSON. The renderer rejects unknown references and duplicate identifiers, and warns when a diagram is likely too dense.

## Contents

- [Root object](#root-object)
- [Groups](#groups)
- [Nodes](#nodes)
- [Edges](#edges)
- [Notes and starter files](#notes-and-starter-files)

## Root object

| Property | Required | Meaning |
| --- | --- | --- |
| `title` | yes | Takeaway-oriented diagram title |
| `subtitle` | no | Scope, date, or one-line framing |
| `direction` | no | `LR` (default) or `TB` |
| `routing` | no | `ortho` (default), `polyline`, or `spline` |
| `groups` | no | System or ownership boundaries |
| `nodes` | yes | Components in the diagram |
| `edges` | no | Directed relationships |
| `show_legend` | no | Render the built-in semantic legend |
| `show_notes` | no | Render `notes` inside the image; defaults to false |
| `notes` | no | Short assumption or scope notes |

## Groups

Each group accepts:

```json
{
  "id": "warehouse",
  "label": "Analytics warehouse",
  "description": "Snowflake · analytics",
  "color": "#4F46E5",
  "fill": "#EEF2FF"
}
```

Use one group per real system, database, platform, or ownership boundary. `color` and `fill` are optional six-digit hex colors.

## Nodes

Each node accepts:

```json
{
  "id": "fct_order",
  "label": "fct_order",
  "subtitle": "Snowflake · analytics",
  "kind": "model",
  "group": "warehouse",
  "description": "Conformed order facts",
  "grain": "1 row per order",
  "details": ["Incremental", "Hourly"],
  "fields": [
    {
      "id": "customer_id",
      "name": "customer_id",
      "type": "UUID",
      "tags": ["FK", "JOIN"],
      "description": "Conformed customer key"
    }
  ]
}
```

Supported `kind` values are `database`, `table`, `view`, `model`, `pipeline`, `api`, `queue`, `file`, `service`, `dashboard`, `output`, and `component`. Only `id` and `label` are required. Use letters, digits, `_`, and `-` in identifiers; do not use dots.

Render `fields` only on `table`, `view`, or `model` nodes. Standard field tags are `PK`, `FK`, `JOIN`, `SLICE`, `GROUP`, `FILTER`, `TIME`, `MEASURE`, `PII`, and `TBD`. Tags are display labels, so use another concise uppercase tag when necessary.

## Edges

Each edge accepts:

```json
{
  "from": "dim_customer.customer_id",
  "to": "fct_order.customer_id",
  "kind": "join",
  "label": "customer_id",
  "cardinality": "1:N",
  "status": "confirmed",
  "constraint": true
}
```

Reference a whole node as `node_id` or a field as `node_id.field_id`. Supported `kind` values are:

- `flow`: ingestion, transformation, or delivery;
- `join`: equality or relationship between keys;
- `aggregate`: grouping, rollup, or measure derivation;
- `filter`: predicate or eligibility logic;
- `lookup`: enrichment from a dimension or mapping;
- `dependency`: non-data dependency;
- `write`: materialization into a destination.

Use `status: "assumed"` or `"tbd"` for an unverified relationship. The renderer makes it red and dashed. Set `constraint` to `false` only when the edge should not affect layout.

## Notes and starter files

Use `notes` as an array of short strings:

```json
"notes": [
  "Amounts are net of refunds.",
  "The customer_id join is confirmed by the warehouse contract."
]
```

Keep notes in the source and delivery text by default. Set `"show_notes": true` only when the image must be fully self-contained and the extra space is acceptable.

Copy `assets/starter-architecture-overview.json` for a component view or `assets/starter-field-lineage.json` for a detailed data view. Preserve the originals.
