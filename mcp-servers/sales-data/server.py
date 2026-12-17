"""Read-only local MCP server over the CSV files in the repo's data/ directory."""
import csv
from collections import Counter, defaultdict
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

DATA_DIR = (Path(__file__).resolve().parents[2] / "data").resolve()
MAX_ROWS = 1_000_000

mcp = MCPServer("sales-data")
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def _datasets() -> dict[str, Path]:
    """Whitelist: dataset name (file stem) -> file, for .csv files directly in data/."""
    return {p.stem: p for p in sorted(DATA_DIR.glob("*.csv")) if p.is_file()}


def _load(name: str) -> tuple[list[str], list[dict[str, str]]]:
    path = _datasets().get(name)
    if path is None:
        raise ValueError(f"Unknown dataset {name!r}. Available: {sorted(_datasets())}")
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = []
        for i, row in enumerate(reader):
            if i >= MAX_ROWS:
                break
            rows.append(row)
        return list(reader.fieldnames or []), rows


def _num(s: str | None) -> float | None:
    try:
        return float(s)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


@mcp.tool(annotations=READ_ONLY)
def list_datasets() -> list[dict]:
    """List available datasets (CSV files in data/) with row counts and columns."""
    out = []
    for name in _datasets():
        cols, rows = _load(name)
        out.append({"name": name, "rows": len(rows), "columns": cols})
    return out


@mcp.tool(annotations=READ_ONLY)
def profile_dataset(name: str) -> dict:
    """Profile a dataset: per-column null count, distinct count, numeric min/max/mean, sample values."""
    cols, rows = _load(name)
    profile = {}
    for c in cols:
        vals = [(r.get(c) or "").strip() for r in rows]
        non_null = [v for v in vals if v != ""]
        info: dict = {
            "nulls": len(vals) - len(non_null),
            "distinct": len(set(non_null)),
            "sample": list(dict.fromkeys(non_null))[:5],
        }
        nums = [n for n in map(_num, non_null) if n is not None]
        if non_null and len(nums) == len(non_null):
            info.update(min=min(nums), max=max(nums), mean=round(sum(nums) / len(nums), 4))
        profile[c] = info
    return {"name": name, "rows": len(rows), "columns": profile}


@mcp.tool(annotations=READ_ONLY)
def find_duplicates(name: str, key_columns: list[str]) -> dict:
    """Find rows sharing the same values in key_columns. Returns up to 50 duplicate groups."""
    cols, rows = _load(name)
    bad = [c for c in key_columns if c not in cols]
    if not key_columns or bad:
        raise ValueError(f"key_columns must be a non-empty subset of {cols}; invalid: {bad}")
    groups: Counter = Counter(tuple(r.get(c) for c in key_columns) for r in rows)
    dups = {k: n for k, n in groups.items() if n > 1}
    return {
        "name": name,
        "key_columns": key_columns,
        "duplicate_groups": len(dups),
        "extra_rows": sum(n - 1 for n in dups.values()),
        "groups": [
            {"key": dict(zip(key_columns, k)), "count": n}
            for k, n in sorted(dups.items(), key=lambda kv: -kv[1])[:50]
        ],
    }


@mcp.tool(annotations=READ_ONLY)
def sales_by(name: str, dimension: str) -> list[dict]:
    """Total sales (quantity * unit_price) and units grouped by a dimension column, highest first."""
    cols, rows = _load(name)
    for needed in (dimension, "quantity", "unit_price"):
        if needed not in cols:
            raise ValueError(f"Column {needed!r} not in dataset; columns: {cols}")
    totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
    skipped = 0
    for r in rows:
        q, p = _num(r["quantity"]), _num(r["unit_price"])
        if q is None or p is None:
            skipped += 1
            continue
        t = totals[r.get(dimension) or "(blank)"]
        t[0] += q * p
        t[1] += q
        t[2] += 1
    result = [
        {dimension: k, "sales": round(v[0], 2), "units": v[1], "rows": v[2]}
        for k, v in sorted(totals.items(), key=lambda kv: -kv[1][0])
    ]
    if skipped:
        result.append({"note": f"{skipped} rows skipped (non-numeric quantity/unit_price)"})
    return result


if __name__ == "__main__":
    mcp.run("stdio")
