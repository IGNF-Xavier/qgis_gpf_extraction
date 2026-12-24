#! python3  # noqa: E265

"""Colonnes exportées et filtre attributaire d'une table.

Deux façons de filtrer sur les valeurs, combinées en ET au filtre géographique :

- **Conditions** : « attribut, opérateur, valeur », combinées en ET ou en OU, regroupables (un groupe
  a sa propre combinaison) — même modèle que l'interface web (`core/attribute_filter.py`) ;
- **Expression QGIS** : saisie libre ou constructeur d'expressions de QGIS, traduite en SQL
  (`core/expression_sql.py`), avec refus clair de ce que le service ne sait pas exécuter.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from qgis.core import QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gpf_extraction.core.i18n import tr, tr_noop
from gpf_extraction.core.attribute_filter import (
    MATCHES,
    NO_VALUE_OPERATORS,
    OPERATORS,
    category,
    is_group,
    operators_for,
)
from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.relations import table_attribute_filter, table_attributes

try:
    from qgis.gui import QgsExpressionBuilderDialog, QgsExpressionLineEdit
except ImportError:  # pragma: no cover - versions très anciennes
    QgsExpressionBuilderDialog = QgsExpressionLineEdit = None

_VALUE_HINTS = {
    "number": tr_noop("nombre, ex. 12,5"),
    "date": tr_noop("date, ex. 2024-01-31"),
    "boolean": tr_noop("oui ou non"),
    "text": tr_noop("texte"),
}

#: Type de champ d'une couche mémoire selon la catégorie du type PostgreSQL.
_MEMORY_FIELD_TYPES = {"number": "double", "date": "date", "boolean": "boolean", "text": "string"}
_INTEGER_TYPES = ("integer", "int", "int4", "smallint", "int2", "bigint", "int8")

#: Index des onglets du filtre.
TAB_CONDITIONS, TAB_EXPRESSION = 0, 1


def _tr(message: str) -> str:
    return QCoreApplication.translate("TableOptionsDialog", message)


def fields_layer(table: StoredDataTable) -> QgsVectorLayer:
    """Couche mémoire vide portant les colonnes de la table (hors géométrie) : elle ne sert qu'à
    présenter les champs au constructeur d'expressions de QGIS (aucune donnée n'est chargée)."""
    fields = []
    for name, pg_type in table.attributes.items():
        cat = category(pg_type)
        if cat == "geometry":
            continue
        base = str(pg_type).lower().split("(")[0].strip()
        kind = "integer" if cat == "number" and base in _INTEGER_TYPES else _MEMORY_FIELD_TYPES[cat]
        fields.append(f"field={quote(name)}:{kind}")
    return QgsVectorLayer("None?" + "&".join(fields), table.name, "memory")


class _ConditionRow(QWidget):
    """Une condition : attribut, opérateur, valeur, bouton de suppression."""

    def __init__(self, table: StoredDataTable, condition: Optional[dict], on_change, on_remove, parent=None):
        super().__init__(parent)
        self._table = table
        self._on_change = on_change
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.cmb_column = QComboBox()
        for name, pg_type in table.attributes.items():
            if operators_for(pg_type):  # pas de condition sur la géométrie
                self.cmb_column.addItem(name, name)
                self.cmb_column.setItemData(self.cmb_column.count() - 1, str(pg_type), Qt.ItemDataRole.ToolTipRole)
        self.cmb_column.currentIndexChanged.connect(self._refresh_operators)
        layout.addWidget(self.cmb_column, 2)

        self.cmb_operator = QComboBox()
        self.cmb_operator.currentIndexChanged.connect(self._refresh_value)
        layout.addWidget(self.cmb_operator, 2)

        self.txt_value = QLineEdit()
        self.txt_value.setMinimumWidth(140)
        self.txt_value.textChanged.connect(lambda _text: self._on_change())
        layout.addWidget(self.txt_value, 3)

        btn_remove = QToolButton()
        btn_remove.setText("✕")
        btn_remove.setToolTip(_tr("Supprimer cette condition"))
        btn_remove.clicked.connect(lambda: on_remove(self))
        layout.addWidget(btn_remove)

        if condition:
            index = self.cmb_column.findData(condition.get("column"))
            if index >= 0:
                self.cmb_column.setCurrentIndex(index)
        self._refresh_operators()
        if condition:
            index = self.cmb_operator.findData(condition.get("op"))
            if index >= 0:
                self.cmb_operator.setCurrentIndex(index)
            self.txt_value.setText(condition.get("value", ""))
        self._refresh_value()

    def _pg_type(self) -> str:
        return str(self._table.attributes.get(self.cmb_column.currentData(), ""))

    def _refresh_operators(self) -> None:
        current = self.cmb_operator.currentData()
        self.cmb_operator.blockSignals(True)
        self.cmb_operator.clear()
        for op in operators_for(self._pg_type()):
            self.cmb_operator.addItem(tr(OPERATORS[op]), op)
        index = self.cmb_operator.findData(current)
        self.cmb_operator.setCurrentIndex(index if index >= 0 else 0)
        self.cmb_operator.blockSignals(False)
        self._refresh_value()

    def _refresh_value(self) -> None:
        op = self.cmb_operator.currentData()
        self.txt_value.setVisible(op not in NO_VALUE_OPERATORS)
        hint = tr(_VALUE_HINTS.get(category(self._pg_type()), tr_noop("valeur")))
        if op == "in":
            hint = _tr("valeurs séparées par des virgules (ou des points-virgules)")
        self.txt_value.setPlaceholderText(hint)
        self._on_change()

    def value(self) -> dict:
        op = self.cmb_operator.currentData()
        return {
            "column": self.cmb_column.currentData(),
            "op": op,
            "value": "" if op in NO_VALUE_OPERATORS else self.txt_value.text(),
        }


class _ConditionList(QWidget):
    """Liste de conditions combinées en ET ou en OU. Au premier niveau elle peut aussi contenir des
    groupes, eux-mêmes des listes de conditions (un seul niveau d'imbrication dans l'interface)."""

    def __init__(self, table: StoredDataTable, items: list, match: str, on_change, allow_groups: bool,
                 on_remove=None, parent=None):
        super().__init__(parent)
        self._table = table
        self._on_change = on_change
        self._allow_groups = allow_groups
        self.children_widgets: list = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.addWidget(QLabel(_tr("Garder les entités qui vérifient") if allow_groups else _tr("Groupe :")))
        self.cmb_match = QComboBox()
        for key, label in MATCHES.items():
            self.cmb_match.addItem(tr(label), key)
        self.cmb_match.setCurrentIndex(max(0, self.cmb_match.findData(match)))
        self.cmb_match.currentIndexChanged.connect(lambda _i: self._on_change())
        header.addWidget(self.cmb_match)
        header.addStretch(1)
        if on_remove is not None:
            btn_remove = QToolButton()
            btn_remove.setText("✕")
            btn_remove.setToolTip(_tr("Supprimer ce groupe"))
            # le groupe est posé dans un cadre : c'est le cadre que la liste parente retire
            btn_remove.clicked.connect(lambda: on_remove(self.parentWidget()))
            header.addWidget(btn_remove)
        layout.addLayout(header)

        self._rows_layout = QVBoxLayout()
        layout.addLayout(self._rows_layout)

        buttons = QHBoxLayout()
        btn_add = QPushButton(_tr("Ajouter une condition"))
        btn_add.clicked.connect(lambda: self.add(None))
        buttons.addWidget(btn_add)
        if allow_groups:
            btn_group = QPushButton(_tr("Ajouter un groupe"))
            btn_group.setToolTip(_tr("Un groupe a sa propre combinaison : par exemple (A ou B) et C."))
            btn_group.clicked.connect(
                lambda: self.add({"match": "or" if self.match() == "and" else "and", "items": [None]})
            )
            buttons.addWidget(btn_group)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        for item in items or []:
            self.add(item)

    def match(self) -> str:
        return self.cmb_match.currentData()

    def add(self, item) -> None:
        if is_group(item) and self._allow_groups:
            frame = QFrame()
            frame.setFrameShape(QFrame.Shape.StyledPanel)
            frame_layout = QVBoxLayout(frame)
            inner = [i for i in item.get("items") or [] if not is_group(i)] or [None]
            frame.group = _ConditionList(
                self._table, inner, item.get("match", "and"), self._on_change, allow_groups=False,
                on_remove=self.remove,
            )
            frame_layout.addWidget(frame.group)
            widget = frame
        else:
            widget = _ConditionRow(self._table, None if is_group(item) else item, self._on_change, self.remove)
        self.children_widgets.append(widget)
        self._rows_layout.addWidget(widget)
        self._on_change()

    def remove(self, widget) -> None:
        if widget in self.children_widgets:
            self.children_widgets.remove(widget)
            widget.setParent(None)
            widget.deleteLater()
            self._on_change()

    def items(self) -> list:
        result = []
        for widget in self.children_widgets:
            if isinstance(widget, _ConditionRow):
                result.append(widget.value())
            else:
                result.append({"match": widget.group.match(), "items": widget.group.items()})
        return result


class TableOptionsDialog(QDialog):
    def __init__(self, table: StoredDataTable, options: Optional[dict] = None, parent=None):
        super().__init__(parent)
        self._table = table
        self._ready = False
        options = options or {}
        self.setWindowTitle(self.tr("Table « {} » : colonnes et filtre").format(table.name))
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)

        # -- Colonnes ---------------------------------------------------------
        grp_columns = QGroupBox(self.tr("Colonnes à exporter"))
        columns_layout = QVBoxLayout(grp_columns)
        kept = set(table_attributes(table, options))
        geom = table.geometry_attribute
        self.list_columns = QListWidget()
        for name, pg_type in table.attributes.items():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(str(pg_type))
            if name == geom:
                item.setText(self.tr("{} (géométrie, toujours exportée)").format(name))
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable)  # visible mais non modifiable
                item.setCheckState(Qt.CheckState.Checked)
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if name in kept else Qt.CheckState.Unchecked)
            self.list_columns.addItem(item)
        self.list_columns.setMaximumHeight(160)
        columns_layout.addWidget(self.list_columns)
        buttons = QHBoxLayout()
        for text, state in ((self.tr("Toutes"), Qt.CheckState.Checked), (self.tr("Aucune"), Qt.CheckState.Unchecked)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, s=state: self._set_all_columns(s))
            buttons.addWidget(button)
        buttons.addStretch(1)
        columns_layout.addLayout(buttons)
        layout.addWidget(grp_columns)

        # -- Filtre -----------------------------------------------------------
        grp_filter = QGroupBox(self.tr("Filtre sur les valeurs (s'ajoute au filtre géographique)"))
        filter_layout = QVBoxLayout(grp_filter)
        self.tabs = QTabWidget()

        conditions_page = QWidget()
        conditions_layout = QVBoxLayout(conditions_page)
        self.conditions = _ConditionList(
            table, options.get("conditions") or [], options.get("match", "and"), self._validate, allow_groups=True
        )
        conditions_layout.addWidget(self.conditions)
        conditions_layout.addStretch(1)
        self.tabs.addTab(conditions_page, self.tr("Conditions"))

        expression_page = QWidget()
        expression_layout = QVBoxLayout(expression_page)
        self._fields_layer = fields_layer(table)
        if QgsExpressionLineEdit is not None:
            self.txt_expression = QgsExpressionLineEdit()
            self.txt_expression.setLayer(self._fields_layer)
            self.txt_expression.setExpression(options.get("expression", ""))
            self.txt_expression.expressionChanged.connect(lambda _text: self._validate())
        else:
            self.txt_expression = QLineEdit(options.get("expression", ""))
            self.txt_expression.textChanged.connect(lambda _text: self._validate())
        expression_layout.addWidget(self.txt_expression)
        self.btn_builder = QPushButton(self.tr("Expression QGIS..."))
        self.btn_builder.setToolTip(
            self.tr("Ouvrir le constructeur d'expressions de QGIS avec les colonnes de cette table.")
        )
        self.btn_builder.setEnabled(QgsExpressionBuilderDialog is not None)
        self.btn_builder.clicked.connect(self._open_builder)
        builder_layout = QHBoxLayout()
        builder_layout.addWidget(self.btn_builder)
        builder_layout.addStretch(1)
        expression_layout.addLayout(builder_layout)
        help_label = QLabel(
            self.tr(
                "Accepté : AND, OR, NOT, parenthèses, =, <>, <, <=, >, >=, LIKE, ILIKE, IN, BETWEEN, "
                "IS NULL, + - * /, || et les fonctions lower, upper, length, trim, coalesce, abs. "
                "L'expression est traduite en SQL pour le service ; le reste est refusé avant le lancement."
            )
        )
        help_label.setWordWrap(True)
        help_label.setStyleSheet("color: #666;")
        expression_layout.addWidget(help_label)
        expression_layout.addStretch(1)
        self.tabs.addTab(expression_page, self.tr("Expression QGIS"))
        if (options.get("expression") or "").strip():
            self.tabs.setCurrentIndex(TAB_EXPRESSION)
        self.tabs.currentChanged.connect(lambda _i: self._validate())
        filter_layout.addWidget(self.tabs)

        self.lbl_preview = QLabel()
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        filter_layout.addWidget(self.lbl_preview)
        layout.addWidget(grp_filter)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self._ready = True
        self._validate()

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    def _set_all_columns(self, state) -> None:
        geom = self._table.geometry_attribute
        for row in range(self.list_columns.count()):
            item = self.list_columns.item(row)
            if item.data(Qt.ItemDataRole.UserRole) != geom:
                item.setCheckState(state)

    def expression(self) -> str:
        if QgsExpressionLineEdit is not None and isinstance(self.txt_expression, QgsExpressionLineEdit):
            return self.txt_expression.expression()
        return self.txt_expression.text()

    def set_expression(self, text: str) -> None:
        if isinstance(self.txt_expression, QLineEdit):
            self.txt_expression.setText(text)
        else:
            self.txt_expression.setExpression(text)
        self._validate()

    def _open_builder(self) -> None:
        dlg = QgsExpressionBuilderDialog(self._fields_layer, self.expression(), self)
        dlg.setWindowTitle(self.tr("Filtre de la table « {} »").format(self._table.name))
        if dlg.exec():
            self.set_expression(dlg.expressionText())

    def _filter_options(self) -> dict:
        if self.tabs.currentIndex() == TAB_EXPRESSION:
            expression = self.expression().strip()
            return {"expression": expression} if expression else {}
        items = self.conditions.items()
        if not items:
            return {}
        options = {"conditions": items}
        if self.conditions.match() != "and":
            options["match"] = self.conditions.match()
        return options

    def _validate(self) -> None:
        if not self._ready:
            return  # lignes créées pendant la construction
        try:
            sql = table_attribute_filter(self._table, self._filter_options())
        except ValueError as exc:
            self.lbl_preview.setText(self.tr("⚠ {}").format(exc))
            self.lbl_preview.setStyleSheet("color: #a33;")
            self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return
        self.lbl_preview.setStyleSheet("")
        self.lbl_preview.setText(
            self.tr("Filtre envoyé : {}").format(sql) if sql else self.tr("Aucun filtre sur les valeurs.")
        )
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    def get_options(self) -> dict:
        """Options choisies ; `{}` si elles reviennent aux valeurs par défaut (toutes les colonnes, sans filtre).
        Seul l'onglet de filtre affiché compte (conditions ou expression)."""
        names = [
            self.list_columns.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.list_columns.count())
            if self.list_columns.item(row).checkState() == Qt.CheckState.Checked
        ]
        options: dict = {}
        if len(names) < len(self._table.attributes):
            options["attributes"] = names
        options.update(self._filter_options())
        return options
