#! python3  # noqa: E265

"""Traduction d'une expression QGIS (constructeur d'expressions) en clause SQL PostgreSQL pour
`relations.<table>.filters`.

QGIS n'expose pas en Python de traducteur d'expressions vers SQL : l'expression est donc parcourue
nœud par nœud et seuls les éléments ci-dessous sont acceptés — le reste est refusé avec un message
clair *avant* le lancement (le service ne contrôle pas le filtre à la création : une fonction qu'il
ne connaît pas fait échouer le job quelques minutes plus tard).

- opérateurs : AND, OR, NOT, =, <>, <, <=, >, >=, LIKE, ILIKE (et NOT), IS / IS NOT, IN / NOT IN,
  BETWEEN / NOT BETWEEN, +, -, *, /, || ;
- fonctions : lower, upper, length, trim, coalesce, abs ;
- colonnes de la table (sauf la géométrie), nombres, textes, booléens, NULL.

Les valeurs sont réécrites comme des littéraux SQL (apostrophes doublées) : rien n'est recopié tel quel.

Attention : `QgsExpression(...).rootNode()` sur une expression temporaire renvoie un nœud dont la mémoire
est libérée aussitôt (valeurs fausses, voire plantage de QGIS) — l'expression est gardée en vie ici.
"""

from __future__ import annotations

from qgis.core import (
    QgsExpression,
    QgsExpressionNodeBinaryOperator,
    QgsExpressionNodeColumnRef,
    QgsExpressionNodeFunction,
    QgsExpressionNodeInOperator,
    QgsExpressionNodeLiteral,
    QgsExpressionNodeUnaryOperator,
)

from gpf_extraction.core.i18n import tr, tr_noop
from gpf_extraction.core.attribute_filter import category, quote_identifier

try:  # QGIS ≥ 3.26
    from qgis.core import QgsExpressionNodeBetweenOperator
except ImportError:  # pragma: no cover - versions anciennes
    QgsExpressionNodeBetweenOperator = None

_B = QgsExpressionNodeBinaryOperator
_BINARY_SQL = {
    int(_B.boOr): "OR",
    int(_B.boAnd): "AND",
    int(_B.boEQ): "=",
    int(_B.boNE): "<>",
    int(_B.boLT): "<",
    int(_B.boLE): "<=",
    int(_B.boGT): ">",
    int(_B.boGE): ">=",
    int(_B.boLike): "LIKE",
    int(_B.boNotLike): "NOT LIKE",
    int(_B.boILike): "ILIKE",
    int(_B.boNotILike): "NOT ILIKE",
    int(_B.boPlus): "+",
    int(_B.boMinus): "-",
    int(_B.boMul): "*",
    int(_B.boDiv): "/",
    int(_B.boConcat): "||",
}
_IS, _IS_NOT = int(_B.boIs), int(_B.boIsNot)
_UNSUPPORTED_BINARY = {
    int(_B.boRegexp): tr_noop("~ (expression régulière)"),
    int(_B.boIntDiv): tr_noop("// (division entière)"),
    int(_B.boMod): tr_noop("% (modulo)"),
    int(_B.boPow): tr_noop("^ (puissance)"),
}

#: Fonctions QGIS acceptées -> fonction PostgreSQL équivalente.
FUNCTIONS = {
    "lower": "lower",
    "upper": "upper",
    "length": "char_length",
    "trim": "trim",
    "coalesce": "coalesce",
    "abs": "abs",
}


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def _is_null(node) -> bool:
    return isinstance(node, QgsExpressionNodeLiteral) and node.value() is None


class _Translator:
    def __init__(self, attribute_types: dict):
        self.types = attribute_types

    def sql(self, node) -> str:
        if isinstance(node, QgsExpressionNodeBinaryOperator):
            return self._binary(node)
        if isinstance(node, QgsExpressionNodeUnaryOperator):
            operand = self.sql(node.operand())
            return f"(NOT {operand})" if int(node.op()) == int(QgsExpressionNodeUnaryOperator.uoNot) else f"(-{operand})"
        if isinstance(node, QgsExpressionNodeInOperator):
            values = ", ".join(self.sql(item) for item in node.list().list())
            return f"({self.sql(node.node())} {'NOT IN' if node.isNotIn() else 'IN'} ({values}))"
        if QgsExpressionNodeBetweenOperator is not None and isinstance(node, QgsExpressionNodeBetweenOperator):
            keyword = "NOT BETWEEN" if node.negate() else "BETWEEN"
            return f"({self.sql(node.node())} {keyword} {self.sql(node.lowerBound())} AND {self.sql(node.higherBound())})"
        if isinstance(node, QgsExpressionNodeColumnRef):
            return self._column(node.name())
        if isinstance(node, QgsExpressionNodeLiteral):
            return _literal(node.value())
        if isinstance(node, QgsExpressionNodeFunction):
            return self._function(node)
        raise ValueError(tr("élément non pris en charge par le service : {}").format(node.dump()))

    def _binary(self, node) -> str:
        op = int(node.op())
        left, right = node.opLeft(), node.opRight()
        if op in (_IS, _IS_NOT):
            # QGIS : `a IS b` compare aussi deux valeurs ; PostgreSQL n'accepte IS qu'avec NULL.
            if _is_null(right):
                return f"({self.sql(left)} {'IS NULL' if op == _IS else 'IS NOT NULL'})"
            keyword = "IS NOT DISTINCT FROM" if op == _IS else "IS DISTINCT FROM"
            return f"({self.sql(left)} {keyword} {self.sql(right)})"
        if op in _UNSUPPORTED_BINARY:
            raise ValueError(tr("opérateur {} non pris en charge").format(tr(_UNSUPPORTED_BINARY[op])))
        if op not in _BINARY_SQL:
            raise ValueError(tr("opérateur non pris en charge : {}").format(node.dump()))
        return f"({self.sql(left)} {_BINARY_SQL[op]} {self.sql(right)})"

    def _column(self, name: str) -> str:
        if name not in self.types:
            raise ValueError(tr("colonne « {} » inconnue dans cette table").format(name))
        if category(self.types[name]) == "geometry":
            raise ValueError(tr("« {} » est la géométrie : le filtre géographique s'en charge déjà").format(name))
        return quote_identifier(name)

    def _function(self, node) -> str:
        name = QgsExpression.Functions()[node.fnIndex()].name()
        if name.lower() not in FUNCTIONS:
            accepted = ", ".join(sorted(FUNCTIONS))
            raise ValueError(
                tr("fonction « {} » non prise en charge par le service (acceptées : {})").format(name, accepted)
            )
        args = node.args().list() if node.args() is not None else []
        return f"{FUNCTIONS[name.lower()]}({', '.join(self.sql(arg) for arg in args)})"


def expression_to_sql(expression: str, attribute_types: dict) -> str:
    """Clause SQL d'une expression QGIS.

    :raises ValueError: expression vide, invalide ou utilisant un élément non pris en charge
        (message en français, affichable tel quel).
    """
    text = (expression or "").strip()
    if not text:
        raise ValueError("expression vide")
    parsed = QgsExpression(text)  # gardée en vie pendant tout le parcours (cf. docstring du module)
    if parsed.hasParserError():
        raise ValueError(f"expression invalide : {parsed.parserErrorString()}")
    sql = _Translator(attribute_types).sql(parsed.rootNode())
    # Parenthèses extérieures superflues retirées (le filtre est de toute façon combiné entre parenthèses).
    if sql.startswith("(") and sql.endswith(")") and _balanced(sql[1:-1]):
        sql = sql[1:-1]
    return sql


def _balanced(text: str) -> bool:
    depth = 0
    quoted = False
    for char in text:
        if char == "'":
            quoted = not quoted
        elif not quoted:
            depth += char == "("
            depth -= char == ")"
            if depth < 0:
                return False
    return depth == 0
