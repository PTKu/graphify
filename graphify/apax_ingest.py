"""apax_ingest.py — Extract SIMATIC-AX package manifests into Graphify nodes/edges.

Reads `apax.yml` (the apax package manifest) and `apax-lock.json` (the resolved
dependency lock) and turns the package + its dependencies into a dependency
graph. Mirrors `mcp_ingest.py`: filename-routed in `extract._get_extractor` so
these files get dependency-aware nodes instead of opaque YAML/JSON keys.

Entry point:
  extract_apax_manifest(path: Path) -> dict[str, list[dict]]

  Returns `{"nodes": [...], "edges": [...]}` on success, or
  `{"nodes": [], "edges": [], "error": "..."}` when the file is malformed,
  oversize, or unreadable.

Schema emitted:
  Node kinds (metadata.apax_kind):
    - apax_manifest_file   the manifest file itself (label = filename)
    - apax_package         this package and every dependency (GLOBAL id, no
                           per-file stem prefix, so the same `@ax/...` package
                           shared across manifests collapses to one node)
  Edge relations:
    - contains      file -> this package
    - depends_on    this package -> dependency  (context = dependency /
                                                  devDependency / catalog)

Notes:
  - `apax.yml` is YAML, but pyyaml is not a graphify dependency. A light
    line-based reader extracts just `name` and the dependency maps — enough for
    the dependency graph, with no new dependency.
  - Versions are carried on the edge `context`/metadata, never baked into a node
    id, so the same package at different versions stays one node.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from graphify.security import sanitize_label


APAX_MANIFEST_FILENAMES: frozenset[str] = frozenset({"apax.yml", "apax-lock.json"})

_MAX_BYTES = 1_048_576  # 1 MiB — same cap as extract_json / mcp_ingest
_DEP_SECTIONS = ("dependencies", "devDependencies", "catalogs")


def is_apax_manifest_path(path: Path) -> bool:
    """Return True when ``path`` is a recognised apax manifest filename."""
    return path.name in APAX_MANIFEST_FILENAMES


def _read_capped(path: Path) -> tuple[str | None, str | None]:
    """Read up to the size cap. Returns (text, error)."""
    try:
        with path.open("rb") as fh:
            raw = fh.read(_MAX_BYTES + 1)
    except OSError as exc:
        return None, f"apax_ingest read error: {exc}"
    if len(raw) > _MAX_BYTES:
        return None, "apax manifest too large to index"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"apax_ingest decode error: {exc}"


def _strip_quotes(token: str) -> str:
    return token.strip().strip("\"'").strip()


def _parse_apax_yaml(text: str) -> tuple[str | None, dict[str, list[str]]]:
    """Light line-based read of apax.yml: package ``name`` and dependency maps.

    Only the keys graphify models are read (name + dependencies /
    devDependencies / catalogs); everything else is ignored. Not a general YAML
    parser — just enough to build the dependency graph without pyyaml.
    """
    name: str | None = None
    sections: dict[str, list[str]] = {s: [] for s in _DEP_SECTIONS}
    current: str | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if indent == 0:
            current = None
            mkey = re.match(r"^([A-Za-z_]\w*)\s*:\s*(.*)$", line)
            if not mkey:
                continue
            key, val = mkey.group(1), mkey.group(2).strip()
            if key == "name" and val:
                name = _strip_quotes(val)
            elif key in sections and not val:
                current = key
        elif current is not None:
            mdep = re.match(r'^("?[^":]+"?)\s*:', line)
            if mdep:
                dep = _strip_quotes(mdep.group(1))
                if dep:
                    sections[current].append(dep)
    return name, sections


def _parse_apax_lock(text: str) -> tuple[str | None, dict[str, list[str]]]:
    """Read apax-lock.json: package ``name`` and dependency maps under ``root``."""
    doc = json.loads(text)
    if not isinstance(doc, dict):
        raise ValueError("root is not an object")
    root = doc.get("root") if isinstance(doc.get("root"), dict) else doc
    name = root.get("name") or doc.get("name")
    sections: dict[str, list[str]] = {s: [] for s in _DEP_SECTIONS}
    for section in _DEP_SECTIONS:
        mapping = root.get(section)
        if isinstance(mapping, dict):
            sections[section] = [k for k in mapping if isinstance(k, str) and k]
    return (name if isinstance(name, str) else None), sections


def extract_apax_manifest(path: Path) -> dict[str, Any]:
    """Parse an apax manifest into Graphify nodes and edges."""
    text, err = _read_capped(path)
    if err is not None:
        return {"nodes": [], "edges": [], "error": err}

    if path.suffix.lower() == ".json":
        try:
            name, sections = _parse_apax_lock(text)
        except (json.JSONDecodeError, ValueError) as exc:
            return {"nodes": [], "edges": [], "error": f"apax_ingest json error: {exc}"}
    else:
        name, sections = _parse_apax_yaml(text)

    str_path = str(path)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_node_ids: set[str] = set()
    seen_edge_keys: set[tuple[str, str, str]] = set()

    file_nid = _make_id(str_path)
    _add_node(nodes, seen_node_ids, nid=file_nid, label=path.name,
              kind="apax_manifest_file", source_file=str_path)

    self_nid = ""
    if name:
        self_nid = _make_id("apax_pkg", name)
        _add_node(nodes, seen_node_ids, nid=self_nid, label=name,
                  kind="apax_package", source_file=str_path)
        _add_edge(edges, seen_edge_keys, source=file_nid, target=self_nid,
                  relation="contains", source_file=str_path)

    owner = self_nid or file_nid
    for section, deps in sections.items():
        for dep in deps:
            dep_nid = _make_id("apax_pkg", dep)
            _add_node(nodes, seen_node_ids, nid=dep_nid, label=dep,
                      kind="apax_package", source_file=str_path)
            _add_edge(edges, seen_edge_keys, source=owner, target=dep_nid,
                      relation="depends_on", source_file=str_path, context=section)

    return {"nodes": nodes, "edges": edges}


# ── Node / edge construction (Graphify schema) ────────────────────────────────


def _add_node(
    nodes: list[dict[str, Any]],
    seen: set[str],
    *,
    nid: str,
    label: str,
    kind: str,
    source_file: str,
) -> None:
    if not nid or nid in seen:
        return
    seen.add(nid)
    nodes.append({
        "id": nid,
        "label": sanitize_label(label),
        "file_type": "code",
        "source_file": source_file,
        "source_location": "L1",
        "metadata": {"apax_kind": kind},
    })


def _add_edge(
    edges: list[dict[str, Any]],
    seen: set[tuple[str, str, str]],
    *,
    source: str,
    target: str,
    relation: str,
    source_file: str,
    context: str | None = None,
) -> None:
    if not source or not target or source == target:
        return
    key = (source, target, relation)
    if key in seen:
        return
    seen.add(key)
    edge: dict[str, Any] = {
        "source": source,
        "target": target,
        "relation": relation,
        "confidence": "EXTRACTED",
        "confidence_score": 1.0,
        "source_file": source_file,
        "source_location": "L1",
        "weight": 1.0,
    }
    if context:
        edge["context"] = context
    edges.append(edge)


def _make_id(*parts: str) -> str:
    """Build a stable node ID. Mirrors extract._make_id normalisation."""
    combined = "_".join(p.strip("_.") for p in parts if p)
    combined = unicodedata.normalize("NFKC", combined)
    cleaned = re.sub(r"[^\w]+", "_", combined, flags=re.UNICODE)
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned.strip("_").casefold()
