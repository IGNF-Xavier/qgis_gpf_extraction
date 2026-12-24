"""Met à jour la traduction anglaise du plugin et la compile.

    python tools/update_translations.py

Relève les textes passés à `tr()` (et les noms de thèmes de `table_themes.json`), réécrit
`resources/i18n/gpf_extraction_en.ts` en gardant les traductions existantes, puis le compile en
`.qm` avec `lrelease` (variable d'environnement LRELEASE, ou le `PATH`). Les textes sans
traduction sont listés : les compléter dans le `.ts` (balise <translation>) puis relancer.

Contextes : le nom de la classe pour `self.tr`, celui cité par la fonction `_tr` du module ou par
`QCoreApplication.translate`, et « GpfExtraction » pour `tr`/`tr_noop` de `core/i18n.py`.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

PLUGIN = Path(__file__).resolve().parent.parent / "gpf_extraction"
TS_FILE = PLUGIN / "resources" / "i18n" / "gpf_extraction_en.ts"
QM_FILE = TS_FILE.with_suffix(".qm")
CORE_CONTEXT = "GpfExtraction"


def _literal(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _helper_context(tree: ast.Module) -> str | None:
    """Contexte écrit dans la fonction `_tr` d'un module, s'il en a une."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_tr":
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "translate":
                    return _literal(call.args[0])
    return None


class _Collector(ast.NodeVisitor):
    def __init__(self, helper_context, found):
        self.helper_context = helper_context
        self.found = found
        self.classes = []

    def visit_ClassDef(self, node):
        self.classes.append(node.name)
        self.generic_visit(node)
        self.classes.pop()

    def visit_Call(self, node):
        func = node.func
        context, argument = None, node.args[0] if node.args else None
        if isinstance(func, ast.Name):
            if func.id in ("tr", "tr_noop"):
                context = CORE_CONTEXT
            elif func.id == "_tr":
                context = self.helper_context
        elif isinstance(func, ast.Attribute):
            if func.attr == "tr" and isinstance(func.value, ast.Name) and func.value.id == "self" and self.classes:
                context = self.classes[-1]
            elif func.attr == "translate" and len(node.args) >= 2 and _literal(node.args[0]):
                context, argument = _literal(node.args[0]), node.args[1]
        text = _literal(argument) if argument is not None else None
        if context and text:
            self.found.setdefault(context, {})[text] = None
        self.generic_visit(node)


def collect_messages(plugin: Path = PLUGIN) -> dict:
    """`{contexte: {texte: None}}`, dans l'ordre du code."""
    found: dict = {}
    for path in sorted(plugin.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        _Collector(_helper_context(tree), found).visit(tree)
    themes = json.loads((plugin / "resources" / "table_themes.json").read_text(encoding="utf-8"))
    for product in themes["products"]:
        for name in [theme["name"] for theme in product["themes"]] + [product["other"]]:
            found.setdefault(CORE_CONTEXT, {})[name] = None
    return found


def read_translations(ts_file: Path = TS_FILE) -> dict:
    """`{(contexte, texte): traduction}` du fichier `.ts` (vide s'il n'existe pas)."""
    if not ts_file.is_file():
        return {}
    translations = {}
    for context in ET.parse(ts_file).getroot().iter("context"):
        name = context.findtext("name")
        for message in context.iter("message"):
            translation = message.findtext("translation")
            if translation:
                translations[(name, message.findtext("source"))] = translation
    return translations


def write_ts(found: dict, translations: dict, ts_file: Path = TS_FILE) -> list:
    """Réécrit le `.ts` ; retourne les `(contexte, texte)` sans traduction."""
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<!DOCTYPE TS>", '<TS version="2.1" language="en" sourcelanguage="fr">']
    missing = []
    for context in sorted(found):
        lines += ["<context>", f"    <name>{escape(context)}</name>"]
        for source in found[context]:
            translation = translations.get((context, source))
            if translation is None:
                missing.append((context, source))
                element = '<translation type="unfinished"></translation>'
            else:
                element = f"<translation>{escape(translation)}</translation>"
            # utf8="true" : sans cela, les anciens `lrelease` (Qt 4) lisent les accents en Latin-1
            attribute = "" if source.isascii() else ' utf8="true"'
            lines += [f"    <message{attribute}>", f"        <source>{escape(source)}</source>", f"        {element}", "    </message>"]
        lines.append("</context>")
    lines.append("</TS>")
    ts_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return missing


def main() -> int:
    found = collect_messages()
    missing = write_ts(found, read_translations())
    print(f"{sum(map(len, found.values()))} textes, {len(missing)} sans traduction")
    for context, source in missing:
        print(f"  [{context}] {source!r}")
    lrelease = os.environ.get("LRELEASE") or shutil.which("lrelease")
    if not lrelease:
        print("lrelease introuvable : le fichier .qm n'a pas été recompilé.", file=sys.stderr)
        return 1
    subprocess.run([lrelease, str(TS_FILE), "-qm", str(QM_FILE)], check=True)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
