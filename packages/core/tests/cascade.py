"""Resolve a property the way GTK's cascade does, for one path of nodes through a sheet.

Enough of CSS for the generated sheets: compound selectors, descendant and
child combinators, `:not()`, and GTK's specificity with later rules winning ties.
"""

import re
from collections.abc import Iterator


def rules(css: str) -> Iterator[tuple[str, str]]:
    """Yield each rule's selectors and declarations, comments and `:root` left out."""
    for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]+)\}", css):
        cleaned = " ".join(re.sub(r"/\*.*?\*/", "", selectors, flags=re.DOTALL).split())
        if cleaned and not cleaned.startswith(":root"):
            yield cleaned, declarations


# A node on the path the cascade is resolved for: element, classes, states.
Node = tuple[str, frozenset[str], frozenset[str]]
_COMPOUND = re.compile(r"(\*|[a-z][\w-]*)?((?:\.[\w-]+|:not\([^)]*\)|:[\w-]+(?:\([^)]*\))?)*)")
_SIMPLE = re.compile(r"\.[\w-]+|:not\([^)]*\)|:[\w-]+(?:\([^)]*\))?")


def node(spec: str, *states: str) -> Node:
    element, *classes = spec.split(".")
    return element, frozenset(classes), frozenset(states)


def _simple_matches(simple: str, node: Node) -> bool:
    if simple.startswith(":not("):
        return not _compound_matches(simple[5:-1], node)
    if simple.startswith("."):
        return simple[1:] in node[1]
    return simple[1:] in node[2]


def _compound_matches(compound: str, node: Node) -> bool:
    element, simples = _COMPOUND.fullmatch(compound).groups()
    if element not in (None, "*", node[0]):
        return False
    return all(_simple_matches(simple, node) for simple in _SIMPLE.findall(simples))


def _selector_matches(parts: list[str], path: list[Node]) -> bool:
    """Match compounds and combinators right to left against the path's last node."""
    if not path or not _compound_matches(parts[-1], path[-1]):
        return False
    if len(parts) == 1:
        return True
    combinator, rest = parts[-2], parts[:-2]
    if combinator == ">":
        return _selector_matches(rest, path[:-1])
    return any(_selector_matches(rest, path[:end]) for end in range(len(path) - 1, 0, -1))


def _specificity(selector: str) -> tuple[int, int]:
    """GTK's order: classes and pseudo-classes, a negation counting as its argument; elements."""
    simples = len(re.findall(r"[.:][\w-]+", selector)) - selector.count(":not(")
    elements = len(re.findall(r"(?:^|[\s>(])([a-z][\w-]*)", selector))
    return simples, elements


def resolve(css: str, path: list[Node], prop: str) -> str | None:
    """Return the value `prop` cascades to on the path's last node, or None if no rule sets it."""
    best: tuple[tuple[int, int], int] | None = None
    value = None
    for index, (selectors, declarations) in enumerate(rules(css)):
        found = re.search(rf"(?m)^\s*{re.escape(prop)}\s*:\s*([^;]+);", declarations)
        if not found:
            continue
        for selector in selectors.split(";")[-1].split(","):
            parts = [part or " " for part in re.split(r"\s*(>)\s*|\s+", selector.strip())]
            if not _selector_matches(parts, path):
                continue
            rank = (_specificity(selector), index)
            if best is None or rank >= best:
                best, value = rank, " ".join(found[1].split())
    return value
