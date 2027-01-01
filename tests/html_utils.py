"""Petit analyseur HTML basé sur la stdlib pour inspecter les réponses Jinja."""
from __future__ import annotations

from html.parser import HTMLParser

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


class Node:
    def __init__(self, tag: str, raw_attrs: list[tuple[str, str | None]], parent: "Node | None"):
        self.tag = tag
        self.raw_attrs = raw_attrs
        self.attrs = {k: ("" if v is None else v) for k, v in raw_attrs}
        self.parent = parent
        self.children: list[Node] = []
        self.data = ""

    def has_attr(self, name: str) -> bool:
        return any(k == name for k, _ in self.raw_attrs)

    @property
    def hidden(self) -> bool:
        return self.has_attr("hidden")

    @property
    def disabled(self) -> bool:
        return self.has_attr("disabled")

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def text(self) -> str:
        parts = [self.data]
        for child in self.children:
            parts.append(child.text())
        return " ".join(p.strip() for p in parts if p.strip())

    def ancestors(self) -> list["Node"]:
        out = []
        node = self.parent
        while node is not None:
            out.append(node)
            node = node.parent
        return out

    def descendants(self) -> list["Node"]:
        out = []
        for child in self.children:
            out.append(child)
            out.extend(child.descendants())
        return out

    def _matches(self, tag: str | None, criteria: dict) -> bool:
        if tag is not None and self.tag != tag:
            return False
        for key, expected in criteria.items():
            attr = "class" if key == "cls" else key.rstrip("_").replace("_", "-")
            if key == "cls":
                if expected not in self.classes():
                    return False
                continue
            actual = self.attrs.get(attr)
            if expected is True:
                if not self.has_attr(attr):
                    return False
            elif expected is False:
                if self.has_attr(attr):
                    return False
            elif expected is None:
                if actual is not None:
                    return False
            elif callable(expected):
                if not expected(actual):
                    return False
            elif actual != str(expected):
                return False
        return True


class Document:
    def __init__(self, root: Node):
        self.root = root

    def find_all(self, tag: str | None = None, **criteria) -> list[Node]:
        return [n for n in self.root.descendants() if n._matches(tag, criteria)]

    def find(self, tag: str | None = None, **criteria) -> list[Node]:
        return self.find_all(tag, **criteria)

    def find_one(self, tag: str | None = None, **criteria) -> Node | None:
        found = self.find_all(tag, **criteria)
        assert len(found) <= 1, f"Plusieurs éléments trouvés pour {tag} {criteria} : {len(found)}"
        return found[0] if found else None

    def by_id(self, element_id: str) -> Node | None:
        return self.find_one(id=element_id)


def parse_html(html: str) -> Document:
    parser = HTMLParser(convert_charrefs=True)
    root = Node("#document", [], None)
    stack = [root]

    class _TreeBuilder(HTMLParser):
        def handle_starttag(self, tag, attrs):
            node = Node(tag, attrs, stack[-1])
            stack[-1].children.append(node)
            if tag not in VOID_TAGS:
                stack.append(node)

        def handle_startendtag(self, tag, attrs):
            stack[-1].children.append(Node(tag, attrs, stack[-1]))

        def handle_endtag(self, tag):
            for i in range(len(stack) - 1, 0, -1):
                if stack[i].tag == tag:
                    del stack[i:]
                    return

        def handle_data(self, data):
            stack[-1].data += data + " "

    builder = _TreeBuilder(convert_charrefs=True)
    builder.feed(html)
    builder.close()
    return Document(root)
