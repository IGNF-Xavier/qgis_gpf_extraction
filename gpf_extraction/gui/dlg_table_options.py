#! python3  # noqa: E265

"""Colonnes exportées et filtre attributaire d'une table.

Le filtre est une suite de conditions « attribut, opérateur, valeur » toutes requises (ET) ;
il est combiné en ET au filtre spatial. Pour une expression plus libre (OU, sous-requêtes),
l'édition avancée du corps de requête (JSON) reste disponible.
"""

from __future__ import annotations

from typing import Optional

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gpf_extraction.core.attribute_filter import NO_VALUE_OPERATORS, OPERATORS, conditions_sql, operators_for
from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.relations import table_attributes

_VALUE_HINTS = {
    "number": "nombre, ex. 12,5",
    "date": "date, ex. 2024-01-31",
    "boolean": "oui ou non",
    "text": "texte",
}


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
        self.txt_value.textChanged.connect(lambda _text: self._on_change())
        layout.addWidget(self.txt_value, 3)

        btn_remove = QToolButton()
        btn_remove.setText("✕")
        btn_remove.setToolTip(self.tr("Supprimer cette condition"))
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

    def tr(self, message: str) -> str:
        return QCoreApplication.translate("TableOptionsDialog", message)

    def _pg_type(self) -> str:
        return str(self._table.attributes.get(self.cmb_column.currentData(), ""))

    def _refresh_operators(self) -> None:
        current = self.cmb_operator.currentData()
        self.cmb_operator.blockSignals(True)
        self.cmb_operator.clear()
        for op in operators_for(self._pg_type()):
            self.cmb_operator.addItem(self.tr(OPERATORS[op]), op)
        index = self.cmb_operator.findData(current)
        self.cmb_operator.setCurrentIndex(index if index >= 0 else 0)
        self.cmb_operator.blockSignals(False)
        self._refresh_value()

    def _refresh_value(self) -> None:
        from gpf_extraction.core.attribute_filter import category

        op = self.cmb_operator.currentData()
        self.txt_value.setVisible(op not in NO_VALUE_OPERATORS)
        hint = self.tr(_VALUE_HINTS.get(category(self._pg_type()), "valeur"))
        if op == "in":
            hint = self.tr("valeurs séparées par des virgules (ou des points-virgules)")
        self.txt_value.setPlaceholderText(hint)
        self._on_change()

    def condition(self) -> dict:
        op = self.cmb_operator.currentData()
        return {
            "column": self.cmb_column.currentData(),
            "op": op,
            "value": "" if op in NO_VALUE_OPERATORS else self.txt_value.text(),
        }


class TableOptionsDialog(QDialog):
    def __init__(self, table: StoredDataTable, options: Optional[dict] = None, parent=None):
        super().__init__(parent)
        self._table = table
        options = options or {}
        self.setWindowTitle(self.tr("Table « {} » : colonnes et filtre").format(table.name))
        self.setMinimumWidth(560)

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
        self.list_columns.setMaximumHeight(180)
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
        grp_filter = QGroupBox(self.tr("Filtre sur les valeurs (toutes les conditions doivent être vraies)"))
        filter_layout = QVBoxLayout(grp_filter)
        self._rows: list[_ConditionRow] = []
        self._rows_layout = QVBoxLayout()
        filter_layout.addLayout(self._rows_layout)
        btn_add = QPushButton(self.tr("Ajouter une condition"))
        btn_add.clicked.connect(lambda: self._add_row(None))
        add_layout = QHBoxLayout()
        add_layout.addWidget(btn_add)
        add_layout.addStretch(1)
        filter_layout.addLayout(add_layout)
        self.lbl_preview = QLabel()
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        filter_layout.addWidget(self.lbl_preview)
        hint = QLabel(
            self.tr(
                "Ce filtre s'ajoute au filtre géographique. Pour combiner des conditions en OU, "
                "utilisez l'édition avancée du corps de requête (JSON)."
            )
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666;")
        filter_layout.addWidget(hint)
        layout.addWidget(grp_filter)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        for condition in options.get("conditions") or []:
            self._add_row(condition)
        self._validate()

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    def _set_all_columns(self, state) -> None:
        geom = self._table.geometry_attribute
        for row in range(self.list_columns.count()):
            item = self.list_columns.item(row)
            if item.data(Qt.ItemDataRole.UserRole) != geom:
                item.setCheckState(state)

    def _add_row(self, condition: Optional[dict]) -> None:
        row = _ConditionRow(self._table, condition, self._validate, self._remove_row, self)
        self._rows.append(row)
        self._rows_layout.addWidget(row)
        self._validate()

    def _remove_row(self, row: _ConditionRow) -> None:
        self._rows.remove(row)
        row.setParent(None)
        row.deleteLater()
        self._validate()

    def _conditions(self) -> list:
        return [row.condition() for row in self._rows]

    def _validate(self) -> None:
        if not hasattr(self, "button_box"):
            return  # lignes recréées pendant la construction
        try:
            sql = conditions_sql(self._conditions(), self._table.attributes)
        except ValueError as exc:
            self.lbl_preview.setText(self.tr("⚠ {}").format(exc))
            self.lbl_preview.setStyleSheet("color: #a33;")
            self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return
        self.lbl_preview.setStyleSheet("")
        self.lbl_preview.setText(self.tr("Filtre : {}").format(sql) if sql else self.tr("Aucun filtre sur les valeurs."))
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    def get_options(self) -> dict:
        """Options choisies ; `{}` si elles reviennent aux valeurs par défaut (toutes les colonnes, sans filtre)."""
        names = [
            self.list_columns.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.list_columns.count())
            if self.list_columns.item(row).checkState() == Qt.CheckState.Checked
        ]
        options: dict = {}
        if len(names) < len(self._table.attributes):
            options["attributes"] = names
        conditions = self._conditions()
        if conditions:
            options["conditions"] = conditions
        return options
