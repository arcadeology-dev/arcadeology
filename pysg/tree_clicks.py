"""Trees whose branches open with a click anywhere on their row."""
from __future__ import annotations

from PySide6.QtWidgets import QTreeWidget


def open_on_click(tree: QTreeWidget) -> None:
    """A click on a closed branch opens it; the arrow closes it. A double click is just two clicks: with Qt's own rule
    the second one would close the branch again."""
    tree.setExpandsOnDoubleClick(False)
    tree.itemClicked.connect(lambda item, _column: item.setExpanded(True) if item.childCount() else None)
