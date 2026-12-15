"""Scoped assessment exports: limit an export to chosen branches of the
requirement tree and/or to a maximum tree depth.

Query parameters (all optional; with neither, the export is unchanged):

* ``nodes``     comma-separated requirement node URNs. Each one brings itself
                and every node below it into the export.
* ``max_depth`` keep only nodes at this depth or shallower; top-level nodes
                are depth 1.
"""

from dataclasses import dataclass
from typing import Iterable, Optional

MAX_SCOPE_NODES = 500


class ExportScopeError(ValueError):
    """Raised for malformed scope parameters (answered with HTTP 400)."""


@dataclass(frozen=True)
class ExportScope:
    node_urns: tuple = ()
    max_depth: Optional[int] = None

    @property
    def is_full(self) -> bool:
        return not self.node_urns and self.max_depth is None


def parse_export_scope(query_params) -> ExportScope:
    raw_nodes = (query_params.get("nodes") or "").strip()
    raw_depth = (query_params.get("max_depth") or "").strip()

    node_urns = tuple(
        dict.fromkeys(u.strip() for u in raw_nodes.split(",") if u.strip())
    )
    if len(node_urns) > MAX_SCOPE_NODES:
        raise ExportScopeError(f"Too many nodes (at most {MAX_SCOPE_NODES}).")

    max_depth = None
    if raw_depth:
        try:
            max_depth = int(raw_depth)
        except ValueError:
            raise ExportScopeError("max_depth must be a whole number.")
        if max_depth < 1:
            raise ExportScopeError("max_depth must be 1 or more.")

    return ExportScope(node_urns=node_urns, max_depth=max_depth)


def scoped_urns(
    nodes: Iterable, scope: ExportScope, include_ancestors: bool = False
) -> Optional[set]:
    """URNs of the requirement nodes inside ``scope``, or None for a full export.

    ``nodes`` is every node of the framework (anything with ``urn`` and
    ``parent_urn``). With ``include_ancestors`` the parents of the selected
    branches are kept too, so a folder-style export can rebuild their path.
    """
    if scope.is_full:
        return None

    parent_of = {n.urn: (n.parent_urn or None) for n in nodes}
    children_of: dict = {}
    for urn, parent in parent_of.items():
        children_of.setdefault(parent, []).append(urn)

    unknown = [u for u in scope.node_urns if u not in parent_of]
    if unknown:
        raise ExportScopeError(
            f"Unknown requirement node(s) for this assessment: {', '.join(unknown[:5])}"
        )

    depth_cache: dict = {}

    def depth(urn: str) -> int:
        if urn in depth_cache:
            return depth_cache[urn]
        chain = []
        current = urn
        # Walk up until a known depth or the root; guard against cycles.
        while current is not None and current not in depth_cache and len(chain) < 100:
            chain.append(current)
            current = parent_of.get(current)
        base = depth_cache.get(current, 0) if current is not None else 0
        for offset, item in enumerate(reversed(chain), start=1):
            depth_cache[item] = base + offset
        return depth_cache[urn]

    if scope.node_urns:
        selected: set = set()
        stack = list(scope.node_urns)
        while stack:
            urn = stack.pop()
            if urn in selected:
                continue
            selected.add(urn)
            stack.extend(children_of.get(urn, []))
    else:
        selected = set(parent_of)

    if scope.max_depth is not None:
        selected = {u for u in selected if depth(u) <= scope.max_depth}

    if include_ancestors:
        for urn in list(selected):
            parent = parent_of.get(urn)
            while parent is not None and parent not in selected:
                selected.add(parent)
                parent = parent_of.get(parent)

    return selected
