from types import SimpleNamespace

import pytest

from core.export_scope import (
    ExportScope,
    ExportScopeError,
    parse_export_scope,
    scoped_urns,
)


def node(urn, parent=None):
    return SimpleNamespace(urn=urn, parent_urn=parent)


# 7.1
# └── 7.1.1
#     ├── 5-108-01
#     │   ├── 5-108-01.01
#     │   └── 5-108-01.02
#     └── 5-108-02
# 7.2
# └── 7.2.1
TREE = [
    node("7.1"),
    node("7.1.1", "7.1"),
    node("5-108-01", "7.1.1"),
    node("5-108-01.01", "5-108-01"),
    node("5-108-01.02", "5-108-01"),
    node("5-108-02", "7.1.1"),
    node("7.2", ""),
    node("7.2.1", "7.2"),
]


class TestParseExportScope:
    def test_empty_params_mean_full_export(self):
        assert parse_export_scope({}).is_full

    def test_nodes_are_split_trimmed_and_deduplicated(self):
        scope = parse_export_scope({"nodes": " 7.1 ,7.2,,7.1 "})
        assert scope.node_urns == ("7.1", "7.2")

    def test_max_depth_is_parsed(self):
        assert parse_export_scope({"max_depth": "2"}).max_depth == 2

    @pytest.mark.parametrize("value", ["0", "-1", "two"])
    def test_invalid_max_depth_is_rejected(self, value):
        with pytest.raises(ExportScopeError):
            parse_export_scope({"max_depth": value})

    def test_too_many_nodes_is_rejected(self):
        with pytest.raises(ExportScopeError):
            parse_export_scope({"nodes": ",".join(f"n{i}" for i in range(501))})


class TestScopedUrns:
    def test_full_scope_returns_none(self):
        assert scoped_urns(TREE, ExportScope()) is None

    def test_selected_node_brings_its_whole_branch(self):
        urns = scoped_urns(TREE, ExportScope(node_urns=("5-108-01",)))
        assert urns == {"5-108-01", "5-108-01.01", "5-108-01.02"}

    def test_several_branches(self):
        urns = scoped_urns(TREE, ExportScope(node_urns=("5-108-02", "7.2")))
        assert urns == {"5-108-02", "7.2", "7.2.1"}

    def test_max_depth_alone_cuts_the_whole_tree(self):
        urns = scoped_urns(TREE, ExportScope(max_depth=2))
        assert urns == {"7.1", "7.1.1", "7.2", "7.2.1"}

    def test_max_depth_is_absolute_within_a_selected_branch(self):
        urns = scoped_urns(TREE, ExportScope(node_urns=("7.1",), max_depth=3))
        assert urns == {"7.1", "7.1.1", "5-108-01", "5-108-02"}

    def test_include_ancestors_keeps_the_path(self):
        urns = scoped_urns(
            TREE, ExportScope(node_urns=("5-108-01",)), include_ancestors=True
        )
        assert urns == {"7.1", "7.1.1", "5-108-01", "5-108-01.01", "5-108-01.02"}

    def test_unknown_node_is_rejected(self):
        with pytest.raises(ExportScopeError):
            scoped_urns(TREE, ExportScope(node_urns=("does-not-exist",)))
