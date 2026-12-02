"""Formatação pt-BR e modelo de tabela compartilhados entre as abas."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from .analyzer import (
    PAPEL_COMPRA, PAPEL_INDEFINIDO, PAPEL_TERCEIRO, PAPEL_VENDA, PAPEIS,
)

CORES_PAPEL = {
    PAPEL_COMPRA: QColor("#1F7A4D"),
    PAPEL_VENDA: QColor("#1F4E79"),
    PAPEL_TERCEIRO: QColor("#8A6D3B"),
    PAPEL_INDEFINIDO: QColor("#C0504D"),
}


def vazio(valor) -> bool:
    if valor is None:
        return True
    try:
        return bool(pd.isna(valor))
    except (TypeError, ValueError):
        return False


def brl(valor) -> str:
    if vazio(valor):
        return ""
    texto = f"{float(valor):,.2f}".replace(
        ",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def num(valor, casas: int = 0) -> str:
    if vazio(valor):
        return ""
    texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(valor, casas: int = 2) -> str:
    if vazio(valor):
        return ""
    return f"{num(valor, casas)}%"


def nome_arquivo(valor) -> str:
    if vazio(valor):
        return ""
    return Path(str(valor)).name


class ModeloTabela(QAbstractTableModel):
    """Modelo pandas -> QTableView (virtualizado, sem widget por linha)."""

    def __init__(
        self,
        df: pd.DataFrame | None = None,
        formatadores: dict[str, Callable] | None = None,
        alinhamentos: dict[str, Qt.AlignmentFlag] | None = None,
        cabecalhos: dict[str, str] | None = None,
        colunas_cor: tuple[str, ...] = ("status", "classe", "papel"),
        aumento_ruim: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._df = df.copy() if df is not None else pd.DataFrame()
        self._formatadores = dict(formatadores or {})
        self._alinhamentos = dict(alinhamentos or {})
        self._cabecalhos = dict(cabecalhos or {})
        self._colunas_cor = tuple(colunas_cor)
        self._aumento_ruim = aumento_ruim

    # ------------------------------ API Qt ------------------------------ #
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._df.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        coluna = self._df.columns[index.column()]
        valor = self._df.iloc[index.row(), index.column()]

        if role == Qt.ItemDataRole.DisplayRole:
            formatador = self._formatadores.get(coluna)
            if formatador is not None:
                try:
                    return formatador(valor)
                except (ValueError, TypeError):
                    return "" if vazio(valor) else str(valor)
            return "" if vazio(valor) else str(valor)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            alinhamento = self._alinhamentos.get(
                coluna, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            return int(alinhamento)

        if role == Qt.ItemDataRole.ForegroundRole and coluna in self._colunas_cor:
            if coluna == "variacao_pct":
                if vazio(valor):
                    return None
                numero = float(valor)
                if self._aumento_ruim:
                    if numero > 0.01:
                        return QColor("#C0504D")
                    if numero < -0.01:
                        return QColor("#1F7A4D")
                else:
                    if numero > 0.01:
                        return QColor("#1F7A4D")
                    if numero < -0.01:
                        return QColor("#C0504D")
                return QColor("#6B7C8C")

            texto = str(valor)
            if coluna == "papel":
                return CORES_PAPEL.get(texto, QColor("#1C2B36"))
            if coluna == "classe":
                return {
                    "A": QColor("#C0504D"), "B": QColor("#E8A33D"),
                    "C": QColor("#6B7C8C"),
                }.get(texto, QColor("#1C2B36"))
            if coluna == "status":
                if texto == "Autorizada":
                    return QColor("#1F7A4D")
                if texto in ("Cancelada", "Denegada"):
                    return QColor("#C0504D")
                return QColor("#6B7C8C")

        return None

    def headerData(self, secao, orientacao, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientacao == Qt.Orientation.Horizontal:
            coluna = self._df.columns[secao]
            return self._cabecalhos.get(coluna, str(coluna))
        return secao + 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    # ------------------------------ utilidades ------------------------------ #
    def atualizar(
        self,
        df: pd.DataFrame,
        formatadores: dict[str, Callable] | None = None,
        alinhamentos: dict[str, Qt.AlignmentFlag] | None = None,
        cabecalhos: dict[str, str] | None = None,
    ) -> None:
        self.beginResetModel()
        self._df = df.copy() if df is not None else pd.DataFrame()
        if formatadores is not None:
            self._formatadores = dict(formatadores)
        if alinhamentos is not None:
            self._alinhamentos = dict(alinhamentos)
        if cabecalhos is not None:
            self._cabecalhos = dict(cabecalhos)
        self.endResetModel()

    def total_linhas(self) -> int:
        return len(self._df)

    def linha(self, indice: int) -> dict:
        if not 0 <= indice < len(self._df):
            return {}
        return self._df.iloc[indice].to_dict()

    def valor_bruto(self, linha: int, coluna: str):
        if coluna not in self._df.columns or not 0 <= linha < len(self._df):
            return None
        return self._df.iloc[linha][coluna]

    def dataframe(self) -> pd.DataFrame:
        return self._df
