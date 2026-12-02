"""Interface desktop (PySide6) do Analisador de NF-e.

A empresa analisada é escolhida na barra superior; o papel de cada nota
(compra / venda / terceiro) é derivado do CNPJ, não do campo tpNF.

Requisitos:
    pip install PySide6 pandas openpyxl matplotlib reportlab
"""
from __future__ import annotations
from core.ui_comum import ModeloTabela, brl, nome_arquivo, num, pct, vazio
from core.repository import Repositorio
from core.analyzer import (
    MESES, PAPEL_COMPRA, PAPEL_INDEFINIDO, PAPEL_TERCEIRO, PAPEL_VENDA,
    Analisador,
)
from core.aba_produtos import AbaProdutos
from core import reports as relatorios
from core import produtos as motor_produtos
from core import config
from core import charts as graficos
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QSizePolicy, QTabWidget, QTableView,
    QVBoxLayout, QWidget,
)
from PySide6.QtGui import QColor, QPalette
from PySide6.QtCore import QModelIndex, QThread, Qt, Signal, Slot
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.backend_qt import NavigationToolbar2QT
import pandas as pd
import matplotlib.pyplot as plt

import logging
import os
import platform
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable

import matplotlib
matplotlib.use("QtAgg")


ARQ_LOG = config.PASTA_DADOS / "app.log"
ARQ_DIAGNOSTICO = config.PASTA_DADOS / "diagnostico.txt"

FILTROS_PAPEL = {
    "Todas": None,
    "Compras": PAPEL_COMPRA,
    "Vendas": PAPEL_VENDA,
    "Terceiros": PAPEL_TERCEIRO,
}

ESTILO = """
QMainWindow, QWidget#central { background: #F5F7FA; }
QLabel { color: #1C2B36; font-size: 13px; background: transparent; }
QLabel#titulo { font-size: 22px; font-weight: 700; color: #1F4E79; }
QLabel#subtitulo { font-size: 12px; color: #6B7C8C; }
QLabel#kpiTitulo { font-size: 10px; color: #6B7C8C; font-weight: 600; }
QLabel#kpiValor { font-size: 19px; font-weight: 700; color: #1F4E79; }
QLabel#secao { font-size: 13px; font-weight: 700; color: #1F4E79; }
QLabel#aviso { font-size: 12px; color: #C0504D; font-weight: 600; }
QFrame#cartao { background: #FFFFFF; border: 1px solid #E1E7EE; border-radius: 9px; }
QFrame#barra { background: #FFFFFF; border: 1px solid #E1E7EE; border-radius: 10px; }
QPushButton {
    background: #E4EAF1; color: #1C2B36; border: none; border-radius: 6px;
    padding: 8px 14px; font-size: 12px; font-weight: 600;
}
QPushButton:hover { background: #D3DDE8; }
QPushButton#primario { background: #1F4E79; color: #FFFFFF; }
QPushButton#primario:hover { background: #2E86AB; }
QPushButton:disabled { background: #EEF2F6; color: #A9B4BF; }
QLineEdit, QComboBox, QDoubleSpinBox {
    background: #FFFFFF; color: #1C2B36;
    border: 1px solid #D3DDE8; border-radius: 6px;
    padding: 6px 9px; font-size: 12px; min-height: 16px;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus { border: 1px solid #2E86AB; }
QLineEdit:disabled, QComboBox:disabled { background: #F2F5F8; color: #A9B4BF; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox::down-arrow {
    image: none; width: 0; height: 0; margin-right: 6px;
    border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid #6B7C8C;
}
QComboBox QAbstractItemView {
    background: #FFFFFF; color: #1C2B36;
    border: 1px solid #D3DDE8; border-radius: 6px; outline: none;
    selection-background-color: #DCE9F5; selection-color: #1C2B36; padding: 2px;
}
QTableView {
    background: #FFFFFF; color: #1C2B36;
    border: 1px solid #E1E7EE; border-radius: 9px;
    gridline-color: #EEF2F6; alternate-background-color: #F7F9FC;
    selection-background-color: #DCE9F5; selection-color: #1C2B36; font-size: 12px;
}
QListWidget {
    background: #FFFFFF; color: #1C2B36; border: 1px solid #E1E7EE;
    border-radius: 6px; font-size: 12px;
}
QHeaderView::section {
    background: #E4EAF1; color: #1C2B36; padding: 7px 6px; border: none;
    border-right: 1px solid #FFFFFF; font-weight: 700; font-size: 11px;
}
QTableCornerButton::section { background: #E4EAF1; border: none; }
QTabWidget::pane {
    border: 1px solid #E1E7EE; border-radius: 9px; background: #FFFFFF; top: -1px;
}
QTabBar::tab {
    background: transparent; padding: 9px 16px; font-size: 12px;
    font-weight: 600; color: #6B7C8C; border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { color: #1F4E79; }
QTabBar::tab:selected { color: #1F4E79; border-bottom: 2px solid #1F4E79; }
QProgressBar {
    border: 1px solid #D3DDE8; border-radius: 6px; background: #EEF2F6;
    text-align: center; font-size: 10px; font-weight: 600; color: #1C2B36;
}
QProgressBar::chunk { background: #2E86AB; border-radius: 5px; }
QCheckBox { font-size: 12px; spacing: 6px; color: #1C2B36; background: transparent; }
QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 3px;
    border: 1px solid #C3CFDB; background: #FFFFFF;
}
QCheckBox::indicator:checked { background: #2E86AB; border: 1px solid #2E86AB; }
QToolTip {
    background: #1C2B36; color: #FFFFFF; border: none;
    padding: 5px 8px; border-radius: 4px; font-size: 12px;
}
QStatusBar { background: #F5F7FA; color: #6B7C8C; font-size: 12px; }
QStatusBar::item { border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #C9D4DF; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #C9D4DF; border-radius: 5px; min-width: 30px; }
"""


def paleta_clara() -> QPalette:
    paleta = QPalette()
    paleta.setColor(QPalette.ColorRole.Window, QColor("#F5F7FA"))
    paleta.setColor(QPalette.ColorRole.WindowText, QColor("#1C2B36"))
    paleta.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    paleta.setColor(QPalette.ColorRole.AlternateBase, QColor("#F7F9FC"))
    paleta.setColor(QPalette.ColorRole.Text, QColor("#1C2B36"))
    paleta.setColor(QPalette.ColorRole.Button, QColor("#E4EAF1"))
    paleta.setColor(QPalette.ColorRole.ButtonText, QColor("#1C2B36"))
    paleta.setColor(QPalette.ColorRole.BrightText, QColor("#C0504D"))
    paleta.setColor(QPalette.ColorRole.Highlight, QColor("#DCE9F5"))
    paleta.setColor(QPalette.ColorRole.HighlightedText, QColor("#1C2B36"))
    paleta.setColor(QPalette.ColorRole.ToolTipBase, QColor("#FFFFFF"))
    paleta.setColor(QPalette.ColorRole.ToolTipText, QColor("#1C2B36"))
    paleta.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8A98A6"))
    paleta.setColor(QPalette.ColorRole.Link, QColor("#2E86AB"))
    return paleta


def configurar_log() -> logging.Logger:
    config.garantir_pastas()
    logger = logging.getLogger("analisador_nfe")
    logger.setLevel(logging.DEBUG)
    if not logger.handlers:
        manipulador = logging.FileHandler(ARQ_LOG, mode="a", encoding="utf-8")
        manipulador.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(message)s",
            datefmt="%d/%m/%Y %H:%M:%S",
        ))
        logger.addHandler(manipulador)
    return logger


def instalar_excepthook(logger: logging.Logger) -> None:
    def _hook(tipo, valor, tb):
        texto = "".join(traceback.format_exception(tipo, valor, tb))
        logger.error("Exceção não tratada:\n%s", texto)
        try:
            if QApplication.instance() is not None:
                QMessageBox.critical(
                    None, "Erro inesperado",
                    f"{tipo.__name__}: {valor}\n\nDetalhes completos em:\n{ARQ_LOG}",
                )
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = _hook


class ThreadSincronizacao(QThread):
    progresso = Signal(int, int, str)
    concluido = Signal(object)
    falhou = Signal(str)

    def __init__(self, repositorio: Repositorio, pasta: Path, parent=None):
        super().__init__(parent)
        self._repositorio = repositorio
        self._pasta = pasta

    def run(self) -> None:  # noqa: D401
        try:
            resumo = self._repositorio.sync(
                self._pasta,
                callback=lambda indice, total, nome: self.progresso.emit(
                    indice, total, nome
                ),
            )
            self.concluido.emit(resumo)
        except Exception as exc:  # noqa: BLE001
            self.falhou.emit(traceback.format_exc() or str(exc))


class DialogoEmpresas(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Empresas monitoradas")
        self.resize(560, 400)
        self.alterado = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        explicacao = QLabel(
            "Cadastre os CNPJs das suas empresas. O app usa o CNPJ selecionado "
            "para saber se cada nota é compra (você é destinatário), venda "
            "(você é emitente) ou de terceiro."
        )
        explicacao.setObjectName("subtitulo")
        explicacao.setWordWrap(True)
        layout.addWidget(explicacao)

        linha = QHBoxLayout()
        self.txt_cnpj = QLineEdit()
        self.txt_cnpj.setPlaceholderText("CNPJ (14 dígitos) ou CPF")
        self.txt_apelido = QLineEdit()
        self.txt_apelido.setPlaceholderText("Apelido (ex.: Matriz, Petshop)")
        linha.addWidget(self.txt_cnpj, 3)
        linha.addWidget(self.txt_apelido, 4)
        botao_add = QPushButton("Adicionar")
        botao_add.setObjectName("primario")
        botao_add.clicked.connect(self._adicionar)
        linha.addWidget(botao_add)
        layout.addLayout(linha)

        self.lista = QListWidget()
        self.lista.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        layout.addWidget(self.lista, 1)

        rodape = QHBoxLayout()
        botao_remover = QPushButton("Remover selecionada")
        botao_remover.clicked.connect(self._remover)
        rodape.addWidget(botao_remover)
        rodape.addStretch(1)
        botao_fechar = QPushButton("Fechar")
        botao_fechar.clicked.connect(self.accept)
        rodape.addWidget(botao_fechar)
        layout.addLayout(rodape)

        self._recarregar_lista()

    def _recarregar_lista(self) -> None:
        self.lista.clear()
        ativo = config.cnpj_ativo()
        for registro in config.listar_cnpjs():
            marcador = "  ✓" if registro["cnpj"] == ativo else ""
            item = QListWidgetItem(
                config.rotulo_doc(registro["cnpj"]) + marcador
            )
            item.setData(Qt.ItemDataRole.UserRole, registro["cnpj"])
            self.lista.addItem(item)

    def _adicionar(self) -> None:
        ok, mensagem = config.adicionar_cnpj(
            self.txt_cnpj.text(), self.txt_apelido.text()
        )
        if not ok:
            QMessageBox.warning(self, "Não foi possível adicionar", mensagem)
            return
        self.alterado = True
        self.txt_cnpj.clear()
        self.txt_apelido.clear()
        self._recarregar_lista()
        self.txt_cnpj.setFocus()

    def _remover(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            QMessageBox.information(
                self, "Seleção", "Selecione uma empresa na lista."
            )
            return
        if config.remover_cnpj(item.data(Qt.ItemDataRole.UserRole)):
            self.alterado = True
            self._recarregar_lista()


class JanelaPrincipal(QMainWindow):
    ROTULOS_ABAS = [
        "Visão geral", "Contrapartes", "Notas", "Produtos", "Gráficos",
        "Pontos de atenção",
    ]
    INDICE_GRAFICOS = 4

    def __init__(self):
        super().__init__()
        config.garantir_pastas()
        self.log = configurar_log()

        self.setWindowTitle("Analisador de NF-e")
        self.resize(1520, 940)
        self.setMinimumSize(1200, 760)

        self.repositorio = Repositorio(config.ARQ_BANCO)
        self.analisador = Analisador(self.repositorio, config.cnpj_ativo())

        self.df_atual = pd.DataFrame()
        self.df_notas = pd.DataFrame()
        self.catalogo = pd.DataFrame()
        self.figura_atual = None
        self.canvas = None
        self.toolbar = None
        self.thread_sync: ThreadSincronizacao | None = None
        self.total_no_banco = 0
        self.papel_atual = PAPEL_INDEFINIDO

        self.log.info("=" * 70)
        self.log.info(
            "Aplicação iniciada | Python %s | PySide6 %s | pandas %s",
            platform.python_version(), self._versao_pyside(), pd.__version__,
        )
        self.log.info(
            "CNPJ ativo: %s | invalidar_cache: %s",
            self.analisador.cnpj_empresa or "(vazio)",
            hasattr(self.analisador, "invalidar_cache"),
        )

        self._montar_interface()
        self._recarregar_empresas()
        self._carregar_dados()

    # ------------------------------------------------------------------ #
    # utilitários
    # ------------------------------------------------------------------ #
    @staticmethod
    def _versao_pyside() -> str:
        try:
            import PySide6
            return PySide6.__version__
        except Exception:  # noqa: BLE001
            return "desconhecida"

    def _seguro(self, rotulo: str, funcao: Callable):
        try:
            return funcao()
        except Exception:  # noqa: BLE001
            detalhe = traceback.format_exc()
            self.log.error("Falha em '%s':\n%s", rotulo, detalhe)
            caixa = QMessageBox(self)
            caixa.setIcon(QMessageBox.Icon.Critical)
            caixa.setWindowTitle(f"Erro em: {rotulo}")
            caixa.setText(f"Não foi possível concluir: {rotulo}.")
            caixa.setInformativeText(
                f"Detalhes completos gravados em:\n{ARQ_LOG}"
            )
            caixa.setDetailedText(detalhe)
            caixa.exec()
            return None

    @staticmethod
    def _contar_xmls(pasta: Path) -> int:
        try:
            return sum(
                1 for p in pasta.rglob("*")
                if p.is_file() and p.suffix.lower() == ".xml"
            )
        except OSError:
            return -1

    def _invalidar_cache(self) -> None:
        metodo = getattr(self.analisador, "invalidar_cache", None)
        if callable(metodo):
            metodo()

    # ------------------------------------------------------------------ #
    # construção da interface
    # ------------------------------------------------------------------ #
    def _montar_interface(self) -> None:
        central = QWidget(objectName="central")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 8)
        layout.setSpacing(10)

        layout.addWidget(self._cabecalho())
        layout.addWidget(self._barra_controle())

        self.abas = QTabWidget()
        self.abas.addTab(self._aba_visao(), self.ROTULOS_ABAS[0])
        self.abas.addTab(self._aba_fornecedores(), self.ROTULOS_ABAS[1])
        self.abas.addTab(self._aba_notas(), self.ROTULOS_ABAS[2])

        self.aba_produtos = AbaProdutos(self)
        self.abas.addTab(self.aba_produtos, self.ROTULOS_ABAS[3])

        self.abas.addTab(self._aba_graficos(), self.ROTULOS_ABAS[4])
        self.abas.addTab(self._aba_alertas(), self.ROTULOS_ABAS[5])
        self.abas.currentChanged.connect(self._ao_trocar_aba)
        layout.addWidget(self.abas, 1)

        self.status_janela = QLabel("Pronto.")
        self.status_janela.setObjectName("subtitulo")

        self.progresso = QProgressBar()
        self.progresso.setTextVisible(True)
        self.progresso.setFixedWidth(280)
        self.progresso.setFixedHeight(16)
        self.progresso.setRange(0, 1)
        self.progresso.setValue(0)
        self.progresso.setFormat("")

        barra = self.statusBar()
        barra.addWidget(self.status_janela, 1)
        barra.addPermanentWidget(self.progresso)

    def _cabecalho(self) -> QWidget:
        caixa = QWidget()
        layout = QVBoxLayout(caixa)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(2)

        titulo = QLabel("Analisador de NF-e")
        titulo.setObjectName("titulo")
        subtitulo = QLabel(
            "Escolha a empresa e a pasta dos XMLs, depois clique em Atualizar. "
            "O papel de cada nota (compra, venda ou terceiro) vem do CNPJ — "
            "não do campo tpNF, que descreve a operação do emitente."
        )
        subtitulo.setObjectName("subtitulo")
        subtitulo.setWordWrap(True)

        layout.addWidget(titulo)
        layout.addWidget(subtitulo)
        return caixa

    def _barra_controle(self) -> QWidget:
        moldura = QFrame(objectName="barra")
        grade = QGridLayout(moldura)
        grade.setContentsMargins(14, 12, 14, 12)
        grade.setHorizontalSpacing(8)
        grade.setVerticalSpacing(10)

        rotulo_pasta = QLabel("Pasta dos XMLs")
        rotulo_pasta.setObjectName("subtitulo")
        grade.addWidget(rotulo_pasta, 0, 0)

        self.txt_pasta = QLineEdit(config.pasta_padrao())
        self.txt_pasta.setPlaceholderText(
            r"Ex.: C:\Dev\Dev-Python\10_analisador_nfe\XMLs"
        )
        grade.addWidget(self.txt_pasta, 0, 1)

        self.btn_pasta = QPushButton("Selecionar pasta")
        self.btn_pasta.setToolTip(
            "A janela de seleção mostra apenas PASTAS — os arquivos .xml "
            "não aparecem nela. É normal: escolha a pasta que os contém."
        )
        self.btn_pasta.clicked.connect(self._selecionar_pasta)
        grade.addWidget(self.btn_pasta, 0, 2)

        self.btn_atualizar = QPushButton("⟳  Atualizar notas")
        self.btn_atualizar.setObjectName("primario")
        self.btn_atualizar.clicked.connect(self._atualizar)
        grade.addWidget(self.btn_atualizar, 0, 3)

        self.btn_diagnostico = QPushButton("Diagnóstico")
        self.btn_diagnostico.clicked.connect(self._mostrar_diagnostico)
        grade.addWidget(self.btn_diagnostico, 0, 4)

        linha1 = QHBoxLayout()
        linha1.setSpacing(8)

        linha1.addWidget(QLabel("Empresa"))
        self.cmb_empresa = QComboBox()
        self.cmb_empresa.setMinimumWidth(280)
        self.cmb_empresa.currentIndexChanged.connect(self._ao_trocar_empresa)
        linha1.addWidget(self.cmb_empresa)

        self.btn_empresas = QPushButton("Gerenciar")
        self.btn_empresas.clicked.connect(self._gerenciar_empresas)
        linha1.addWidget(self.btn_empresas)

        separador = QLabel("|")
        separador.setObjectName("subtitulo")
        linha1.addWidget(separador)

        linha1.addWidget(QLabel("Papel"))
        self.cmb_papel = QComboBox()
        self.cmb_papel.addItems(list(FILTROS_PAPEL))
        self.cmb_papel.setMinimumWidth(120)
        self.cmb_papel.currentIndexChanged.connect(self._carregar_dados)
        linha1.addWidget(self.cmb_papel)

        linha1.addWidget(QLabel("Ano"))
        self.cmb_ano = QComboBox()
        self.cmb_ano.addItem("Todos")
        self.cmb_ano.setMinimumWidth(96)
        self.cmb_ano.currentIndexChanged.connect(self._carregar_dados)
        linha1.addWidget(self.cmb_ano)

        linha1.addWidget(QLabel("Mês"))
        self.cmb_mes = QComboBox()
        self.cmb_mes.addItem("Todos")
        for sigla in MESES.values():
            self.cmb_mes.addItem(sigla)
        self.cmb_mes.setMinimumWidth(88)
        self.cmb_mes.setMaxVisibleItems(13)
        self.cmb_mes.currentIndexChanged.connect(self._carregar_dados)
        linha1.addWidget(self.cmb_mes)

        self.chk_canceladas = QCheckBox("Incluir canceladas/denegadas")
        self.chk_canceladas.stateChanged.connect(self._carregar_dados)
        linha1.addWidget(self.chk_canceladas)

        linha1.addStretch(1)
        grade.addLayout(linha1, 1, 0, 1, 5)

        linha2 = QHBoxLayout()
        linha2.setSpacing(8)
        linha2.addStretch(1)

        self.btn_excel = QPushButton("Gerar Excel")
        self.btn_excel.clicked.connect(self._gerar_excel)
        linha2.addWidget(self.btn_excel)

        self.btn_pdf = QPushButton("Gerar PDF")
        self.btn_pdf.clicked.connect(self._gerar_pdf)
        linha2.addWidget(self.btn_pdf)

        self.btn_relatorios = QPushButton("Abrir relatórios")
        self.btn_relatorios.clicked.connect(
            lambda: self.abrir_arquivo(config.PASTA_RELATORIOS)
        )
        linha2.addWidget(self.btn_relatorios)

        grade.addLayout(linha2, 2, 0, 1, 5)
        grade.setColumnStretch(1, 1)
        return moldura

    # ------------------------------------------------------------------ #
    # abas
    # ------------------------------------------------------------------ #
    def _aba_visao(self) -> QWidget:
        pagina = QWidget()
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        cartoes = QHBoxLayout()
        cartoes.setSpacing(8)
        definicoes = [
            ("Valor total", "valor_total"),
            ("Notas", "notas"),
            ("Contrapartes", "contrapartes"),
            ("Ticket médio", "ticket_medio"),
            ("ICMS destacado", "icms"),
            ("PIS + COFINS", "pis_cofins"),
        ]
        self.labels_kpi: dict[str, QLabel] = {}
        self.titulos_kpi: dict[str, QLabel] = {}
        for titulo, chave in definicoes:
            cartao = QFrame(objectName="cartao")
            interno = QVBoxLayout(cartao)
            interno.setContentsMargins(12, 10, 12, 10)
            interno.setSpacing(2)
            rotulo = QLabel(titulo)
            rotulo.setObjectName("kpiTitulo")
            valor = QLabel("—")
            valor.setObjectName("kpiValor")
            interno.addWidget(rotulo)
            interno.addWidget(valor)
            cartoes.addWidget(cartao, 1)
            self.labels_kpi[chave] = valor
            self.titulos_kpi[chave] = rotulo

        layout.addLayout(cartoes)

        cabecalho = QLabel("Evolução mensal")
        cabecalho.setObjectName("secao")
        layout.addWidget(cabecalho)

        self.tabela_mensal = self._nova_tabela()
        self.modelo_mensal = ModeloTabela()
        self.tabela_mensal.setModel(self.modelo_mensal)
        layout.addWidget(self.tabela_mensal, 1)

        self.lbl_periodo = QLabel("")
        self.lbl_periodo.setObjectName("subtitulo")
        self.lbl_periodo.setWordWrap(True)
        layout.addWidget(self.lbl_periodo)

        self.lbl_aviso = QLabel("")
        self.lbl_aviso.setObjectName("aviso")
        self.lbl_aviso.setWordWrap(True)
        self.lbl_aviso.setVisible(False)
        layout.addWidget(self.lbl_aviso)
        return pagina

    def _aba_fornecedores(self) -> QWidget:
        pagina = QWidget()
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        barra = QHBoxLayout()
        self.lbl_busca = QLabel("Buscar contraparte")
        barra.addWidget(self.lbl_busca)

        self.txt_busca = QLineEdit()
        self.txt_busca.setPlaceholderText("Nome ou CNPJ/CPF")
        self.txt_busca.setMaximumWidth(380)
        self.txt_busca.textChanged.connect(self._render_fornecedores)
        barra.addWidget(self.txt_busca)

        self.lbl_resumo_fornecedores = QLabel("")
        self.lbl_resumo_fornecedores.setObjectName("subtitulo")
        barra.addWidget(self.lbl_resumo_fornecedores)
        barra.addStretch(1)
        layout.addLayout(barra)

        self.tabela_fornecedores = self._nova_tabela()
        self.modelo_fornecedores = ModeloTabela()
        self.tabela_fornecedores.setModel(self.modelo_fornecedores)
        layout.addWidget(self.tabela_fornecedores, 1)
        return pagina

    def _aba_notas(self) -> QWidget:
        pagina = QWidget()
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.tabela_notas = self._nova_tabela()
        self.modelo_notas = ModeloTabela()
        self.tabela_notas.setModel(self.modelo_notas)
        self.tabela_notas.doubleClicked.connect(self._abrir_xml_selecionado)
        layout.addWidget(self.tabela_notas, 1)

        dica = QLabel(
            "Dica: dê duplo clique em uma nota para abrir o XML original."
        )
        dica.setObjectName("subtitulo")
        layout.addWidget(dica)
        return pagina

    def _aba_graficos(self) -> QWidget:
        pagina = QWidget()
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        barra = QHBoxLayout()
        self.graficos_disponiveis = {
            "Total por mês (barras + acumulado)": self._grafico_mensal,
            "Top 10 contrapartes por valor": self._grafico_fornecedores,
            "Curva ABC / Pareto": self._grafico_pareto,
            "Participação das contrapartes": self._grafico_participacao,
            "Evolução mensal por contraparte (top 5)": self._grafico_empilhado,
            "Ticket médio por mês": self._grafico_ticket,
            "Impostos destacados por mês": self._grafico_impostos,
            "Top 12 produtos por valor": self._grafico_top_produtos,
        }
        self.cmb_grafico = QComboBox()
        self.cmb_grafico.addItems(list(self.graficos_disponiveis))
        self.cmb_grafico.setMinimumWidth(340)
        self.cmb_grafico.currentIndexChanged.connect(self._desenhar_grafico)
        barra.addWidget(self.cmb_grafico)

        self.btn_salvar_img = QPushButton("Salvar imagem")
        self.btn_salvar_img.clicked.connect(self._salvar_imagem)
        barra.addWidget(self.btn_salvar_img)

        self.btn_redesenhar = QPushButton("Atualizar gráfico")
        self.btn_redesenhar.clicked.connect(self._desenhar_grafico)
        barra.addWidget(self.btn_redesenhar)
        barra.addStretch(1)
        layout.addLayout(barra)

        self.area_grafico = QWidget()
        self.layout_grafico = QVBoxLayout(self.area_grafico)
        self.layout_grafico.setContentsMargins(0, 0, 0, 0)
        self.area_grafico.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout.addWidget(self.area_grafico, 1)
        return pagina

    def _aba_alertas(self) -> QWidget:
        pagina = QWidget()
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        titulo = QLabel("Pontos de atenção da base")
        titulo.setObjectName("secao")
        layout.addWidget(titulo)

        self.tabela_alertas = self._nova_tabela()
        self.modelo_alertas = ModeloTabela()
        self.tabela_alertas.setModel(self.modelo_alertas)
        self.tabela_alertas.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.tabela_alertas, 1)

        nota = QLabel(
            "Estes apontamentos não alteram os totais: são sinais de qualidade "
            "de dado fiscal e de possíveis divergências que merecem conferência "
            "antes de escriturar."
        )
        nota.setObjectName("subtitulo")
        nota.setWordWrap(True)
        layout.addWidget(nota)
        return pagina

    def _nova_tabela(self) -> QTableView:
        vista = QTableView()
        vista.setAlternatingRowColors(True)
        vista.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        vista.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        vista.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        vista.setWordWrap(False)
        vista.verticalHeader().setVisible(False)
        vista.verticalHeader().setDefaultSectionSize(26)
        vista.horizontalHeader().setStretchLastSection(True)
        vista.horizontalHeader().setHighlightSections(False)
        vista.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        return vista

    # ------------------------------------------------------------------ #
    # empresas
    # ------------------------------------------------------------------ #
    def _recarregar_empresas(self) -> None:
        registros = config.listar_cnpjs()
        ativo = config.cnpj_ativo()

        self.cmb_empresa.blockSignals(True)
        self.cmb_empresa.clear()
        if not registros:
            self.cmb_empresa.addItem("(nenhuma empresa cadastrada)", "")
        else:
            for registro in registros:
                self.cmb_empresa.addItem(
                    config.rotulo_doc(registro["cnpj"]), registro["cnpj"]
                )
            indice = self.cmb_empresa.findData(ativo)
            self.cmb_empresa.setCurrentIndex(indice if indice >= 0 else 0)
        self.cmb_empresa.blockSignals(False)

        self.analisador.definir_empresa(ativo)

    @Slot()
    def _gerenciar_empresas(self) -> None:
        dialogo = DialogoEmpresas(self)
        dialogo.exec()
        if dialogo.alterado:
            self._recarregar_empresas()
            self._carregar_dados()
            self.status_janela.setText("Cadastro de empresas atualizado.")

    @Slot(int)
    def _ao_trocar_empresa(self, _indice: int) -> None:
        documento = self.cmb_empresa.currentData() or ""
        if not documento:
            return
        config.definir_cnpj_ativo(documento)
        self.analisador.definir_empresa(documento)
        self.log.info("CNPJ ativo alterado para %s", documento)
        self._carregar_dados()

    # ------------------------------------------------------------------ #
    # sincronização
    # ------------------------------------------------------------------ #
    @Slot()
    def _selecionar_pasta(self) -> None:
        inicial = self.txt_pasta.text().strip() or str(Path.home())
        escolhida = QFileDialog.getExistingDirectory(
            self,
            "Selecione a pasta que contém os XMLs (a janela mostra apenas pastas)",
            inicial,
        )
        if escolhida:
            self.txt_pasta.setText(escolhida)
            config.salvar_pasta(escolhida)
            quantidade = self._contar_xmls(Path(escolhida))
            self.log.info(
                "Pasta selecionada: %s (%s XMLs)", escolhida, quantidade
            )
            self.status_janela.setText(
                f"Pasta selecionada: {escolhida} — "
                f"{quantidade} XML(s) encontrados. Clique em Atualizar notas."
            )

    @Slot()
    def _atualizar(self) -> None:
        if self.thread_sync is not None and self.thread_sync.isRunning():
            self.status_janela.setText(
                "A leitura anterior ainda está em andamento."
            )
            return

        texto = self.txt_pasta.text().strip()
        pasta = Path(texto) if texto else None

        if pasta is None or not pasta.is_dir():
            self.log.warning("Pasta inválida informada: %r", texto)
            QMessageBox.warning(
                self, "Pasta inválida",
                "Informe ou selecione uma pasta válida contendo os XMLs das "
                f"notas.\n\nValor atual do campo: {texto or '(vazio)'}",
            )
            return

        quantidade = self._contar_xmls(pasta)
        self.log.info(
            "Atualização solicitada | pasta=%s | xmls=%s", pasta, quantidade
        )

        if quantidade == 0:
            QMessageBox.information(
                self, "Nenhum XML na pasta",
                f"A pasta foi lida, mas não contém nenhum arquivo .xml:\n\n"
                f"{pasta}\n\nConfirme se é a pasta onde o Gestor deposita os "
                "XMLs autorizados. Subpastas também são verificadas.",
            )
            return

        config.salvar_pasta(str(pasta))
        self.btn_atualizar.setEnabled(False)
        self.btn_pasta.setEnabled(False)
        self.progresso.setRange(0, 0)
        self.progresso.setFormat("Lendo...")
        self.status_janela.setText(
            f"Lendo {quantidade} XML(s) em {pasta.name}..."
        )

        self.thread_sync = ThreadSincronizacao(
            self.repositorio, pasta, parent=self
        )
        self.thread_sync.progresso.connect(self._ao_progresso)
        self.thread_sync.concluido.connect(self._ao_concluir)
        self.thread_sync.falhou.connect(self._ao_falhar)
        self.thread_sync.start()

    @Slot(int, int, str)
    def _ao_progresso(self, indice: int, total: int, nome: str) -> None:
        if self.progresso.maximum() != total:
            self.progresso.setRange(0, total)
        self.progresso.setValue(indice)
        self.progresso.setFormat(f"{indice}/{total} · %p%")
        self.status_janela.setText(f"Processando {indice}/{total} — {nome}")

    @Slot(object)
    def _ao_concluir(self, resumo: dict) -> None:
        try:
            duracao = (resumo["fim"] - resumo["inicio"]).total_seconds()
            self.log.info(
                "Sincronização concluída em %.2fs | arquivos=%s novos=%s "
                "atualizados=%s sem_alteracao=%s eventos=%s ignorados=%s erros=%s",
                duracao, resumo.get("arquivos"), resumo.get("novos"),
                resumo.get("atualizados"), resumo.get("sem_alteracao"),
                resumo.get("eventos"), resumo.get("ignorados"),
                len(resumo.get("erros", [])),
            )
            for erro in resumo.get("erros", [])[:50]:
                self.log.warning("Arquivo não importado: %s", erro)

            self._invalidar_cache()
            self._carregar_dados_interno()

            papeis = self.analisador.resumo_papeis(
                self.analisador.notas(incluir_canceladas=True)
            )
            texto = (
                f"Leitura concluída em {duracao:.1f}s — "
                f"arquivos: {resumo.get('arquivos', 0)}, "
                f"novos: {resumo.get('novos', 0)}, "
                f"atualizados: {resumo.get('atualizados', 0)}, "
                f"já importados: {resumo.get('sem_alteracao', 0)} "
                f"| {papeis[PAPEL_COMPRA]} compra(s), "
                f"{papeis[PAPEL_VENDA]} venda(s), "
                f"{papeis[PAPEL_TERCEIRO]} terceiro(s)"
            )
            if self.lbl_aviso.isVisible():
                self.status_janela.setText(
                    "Leitura concluída. Veja o aviso na aba Visão geral."
                )
            else:
                self.status_janela.setText(texto)

            if resumo.get("erros"):
                detalhe = "\n".join(resumo["erros"][:15])
                QMessageBox.warning(
                    self, "Arquivos não importados",
                    f"{len(resumo['erros'])} arquivo(s) com problema:"
                    f"\n\n{detalhe}\n\nLog completo em:\n{ARQ_LOG}",
                )
        except Exception:  # noqa: BLE001
            detalhe = traceback.format_exc()
            self.log.error("Falha ao concluir a sincronização:\n%s", detalhe)
            self.status_janela.setText(
                "Sincronização concluída com erro ao exibir os dados."
            )
            caixa = QMessageBox(self)
            caixa.setIcon(QMessageBox.Icon.Critical)
            caixa.setWindowTitle("Erro ao exibir os dados")
            caixa.setText(
                "Os XMLs foram processados, mas houve erro ao carregar os "
                "dados na tela."
            )
            caixa.setInformativeText(f"Detalhes gravados em:\n{ARQ_LOG}")
            caixa.setDetailedText(detalhe)
            caixa.exec()
        finally:
            self.progresso.setRange(0, 1)
            self.progresso.setValue(0)
            self.progresso.setFormat("")
            self.btn_atualizar.setEnabled(True)
            self.btn_pasta.setEnabled(True)

    @Slot(str)
    def _ao_falhar(self, mensagem: str) -> None:
        self.log.error("Falha na sincronização:\n%s", mensagem)
        self.progresso.setRange(0, 1)
        self.progresso.setValue(0)
        self.progresso.setFormat("")
        self.btn_atualizar.setEnabled(True)
        self.btn_pasta.setEnabled(True)
        self.status_janela.setText("Falha na atualização.")

        caixa = QMessageBox(self)
        caixa.setIcon(QMessageBox.Icon.Critical)
        caixa.setWindowTitle("Erro na atualização")
        caixa.setText("Falha ao ler a pasta de XMLs.")
        caixa.setInformativeText(f"Detalhes gravados em:\n{ARQ_LOG}")
        caixa.setDetailedText(mensagem)
        caixa.exec()

    # ------------------------------------------------------------------ #
    # carregamento
    # ------------------------------------------------------------------ #
    def _filtros(self) -> dict:
        ano_texto = self.cmb_ano.currentText()
        ano = None if ano_texto in ("", "Todos") else int(ano_texto)

        mes_texto = self.cmb_mes.currentText()
        mes = None
        if mes_texto not in ("", "Todos"):
            for numero_mes, sigla in MESES.items():
                if sigla == mes_texto:
                    mes = numero_mes
                    break

        return {
            "ano": ano,
            "mes": mes,
            "papel": FILTROS_PAPEL.get(self.cmb_papel.currentText()),
            "incluir_canceladas": self.chk_canceladas.isChecked(),
        }

    @Slot()
    def _carregar_dados(self) -> None:
        self._seguro("carregar dados", self._carregar_dados_interno)

    def _carregar_dados_interno(self) -> None:
        anos = self.analisador.anos()
        self.cmb_ano.blockSignals(True)
        selecionado = self.cmb_ano.currentText()
        self.cmb_ano.clear()
        self.cmb_ano.addItem("Todos")
        self.cmb_ano.addItems([str(a) for a in anos])
        indice = self.cmb_ano.findText(selecionado)
        self.cmb_ano.setCurrentIndex(indice if indice >= 0 else 0)
        self.cmb_ano.blockSignals(False)

        filtros = self._filtros()
        todas = self.analisador.notas(incluir_canceladas=True)
        self.total_no_banco = len(todas)
        self.df_atual = self.analisador.notas(**filtros)
        self.papel_atual = self.analisador.papel_predominante(self.df_atual)

        self.log.debug(
            "Filtros=%s | notas=%s | banco=%s | papel predominante=%s",
            filtros, len(self.df_atual), self.total_no_banco, self.papel_atual,
        )

        self._render_kpis()
        self._render_mensal()
        self._render_fornecedores()
        self._render_notas()
        self._render_alertas()
        self.recalcular_produtos()
        self._desenhar_grafico()
        self._atualizar_contadores()
        self._avaliar_vazio(filtros, todas)

    @Slot()
    def recalcular_produtos(self) -> None:
        """Recalcula a aba de produtos com as notas filtradas pela janela."""
        self._seguro("calcular produtos", self._recalcular_produtos_interno)

    def _recalcular_produtos_interno(self) -> None:
        self.aba_produtos.atualizar(self.df_atual, self.papel_atual)
        self.catalogo = self.aba_produtos.catalogo

    def _avaliar_vazio(self, filtros: dict, todas: pd.DataFrame) -> None:
        if not self.df_atual.empty:
            self.lbl_aviso.setVisible(False)
            return

        if self.total_no_banco == 0:
            self.lbl_aviso.setVisible(False)
            self.status_janela.setText(
                "Nenhuma nota no banco local. Informe a pasta dos XMLs e "
                "clique em Atualizar."
            )
            return

        resumo = self.analisador.resumo_papeis(todas)
        dicas: list[str] = []

        if not self.analisador.cnpj_empresa:
            dicas.append(
                "o CNPJ da sua empresa não está configurado — clique em "
                "Gerenciar e cadastre-o para separar compras, vendas e terceiros"
            )
        if filtros["papel"] == PAPEL_COMPRA and resumo[PAPEL_COMPRA] == 0:
            dicas.append(
                "não há notas de compra para este CNPJ — tente Vendas ou Todas"
            )
        if filtros["papel"] == PAPEL_VENDA and resumo[PAPEL_VENDA] == 0:
            dicas.append(
                "não há notas de venda para este CNPJ — tente Compras ou Todas"
            )
        if filtros["papel"] == PAPEL_TERCEIRO and resumo[PAPEL_TERCEIRO] == 0:
            dicas.append("não há notas de terceiros na base")
        if filtros["ano"] is not None:
            dicas.append(f"nenhuma nota no ano {filtros['ano']}")
        if filtros["mes"] is not None:
            dicas.append("nenhuma nota no mês selecionado")
        if not filtros["incluir_canceladas"]:
            dicas.append("notas canceladas/denegadas estão ocultas")

        texto = (
            f"Banco com {self.total_no_banco} nota(s): "
            f"{resumo[PAPEL_COMPRA]} compra(s), "
            f"{resumo[PAPEL_VENDA]} venda(s), "
            f"{resumo[PAPEL_TERCEIRO]} terceiro(s), "
            f"{resumo[PAPEL_INDEFINIDO]} sem papel definido."
        )
        if dicas:
            texto += (
                " O filtro atual não retornou nada porque "
                + "; ".join(dicas) + "."
            )

        self.lbl_aviso.setText(texto)
        self.lbl_aviso.setVisible(True)
        self.status_janela.setText("O filtro atual não retornou notas.")
        self.log.info("Resultado vazio: %s", texto)

    def _atualizar_contadores(self) -> None:
        contagens = {
            0: self.modelo_mensal.total_linhas(),
            1: self.modelo_fornecedores.total_linhas(),
            2: self.modelo_notas.total_linhas(),
            3: self.aba_produtos.total_linhas(),
            5: self.modelo_alertas.total_linhas(),
        }
        for indice, rotulo in enumerate(self.ROTULOS_ABAS):
            total = contagens.get(indice)
            self.abas.setTabText(
                indice, rotulo if total is None else f"{rotulo} ({total})"
            )

    # ------------------------------------------------------------------ #
    # renderização
    # ------------------------------------------------------------------ #
    def _render_kpis(self) -> None:
        kpis = self.analisador.kpis(self.df_atual)
        papel = self.papel_atual

        self.labels_kpi["valor_total"].setText(brl(kpis["valor_total"]))
        self.labels_kpi["notas"].setText(num(kpis["notas"]))
        self.labels_kpi["contrapartes"].setText(num(kpis["contrapartes"]))
        self.labels_kpi["ticket_medio"].setText(brl(kpis["ticket_medio"]))
        self.titulos_kpi["contrapartes"].setText(
            self.analisador.rotulo_contraparte(papel).upper()
        )

        if papel == PAPEL_COMPRA:
            self.titulos_kpi["icms"].setText("CRÉDITO ICMS")
            self.labels_kpi["icms"].setText(brl(kpis["credito_icms"]))
            self.titulos_kpi["pis_cofins"].setText("PIS + COFINS (CRÉDITO)")
            self.labels_kpi["pis_cofins"].setText(
                brl(kpis["credito_pis_cofins"])
            )
        elif papel == PAPEL_VENDA:
            self.titulos_kpi["icms"].setText("DÉBITO ICMS")
            self.labels_kpi["icms"].setText(brl(kpis["debito_icms"]))
            self.titulos_kpi["pis_cofins"].setText("PIS + COFINS (DÉBITO)")
            self.labels_kpi["pis_cofins"].setText(
                brl(kpis["debito_pis_cofins"])
            )
        else:
            self.titulos_kpi["icms"].setText("ICMS DESTACADO")
            self.labels_kpi["icms"].setText(brl(kpis["icms_destacado"]))
            self.titulos_kpi["pis_cofins"].setText("PIS + COFINS")
            self.labels_kpi["pis_cofins"].setText(
                brl(kpis["credito_pis_cofins"] + kpis["debito_pis_cofins"])
            )

        self.lbl_periodo.setText(
            f"Período: {kpis['periodo']}   •   "
            f"Compras: {kpis['qtd_compras']}   •   "
            f"Vendas: {kpis['qtd_vendas']}   •   "
            f"Terceiros: {kpis['qtd_terceiros']}   •   "
            f"Itens: {num(kpis['itens'])}   •   "
            f"Maior contraparte: {kpis['maior_contraparte']}   •   "
            f"ST: {brl(kpis['st'])}   •   Frete: {brl(kpis['frete'])}"
        )

    def _render_mensal(self) -> None:
        mensal = self.analisador.mensal(self.df_atual)
        colunas = [
            "rotulo", "notas", "valor", "ticket_medio", "icms", "ipi", "st",
            "variacao",
        ]
        dados = mensal[colunas] if not mensal.empty else mensal
        rotulo_icms = self.analisador.rotulo_icms(self.papel_atual)
        self.modelo_mensal.atualizar(
            dados,
            formatadores={
                "notas": lambda v: num(v),
                "valor": brl,
                "ticket_medio": brl,
                "icms": brl,
                "ipi": brl,
                "st": brl,
                "variacao": lambda v: pct(v, 1),
            },
            alinhamentos={
                "rotulo": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "notas": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "valor": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "ticket_medio": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "icms": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "ipi": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "st": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "variacao": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
            },
            cabecalhos={
                "rotulo": "Mês", "notas": "Notas", "valor": "Valor",
                "ticket_medio": "Ticket médio", "icms": rotulo_icms,
                "ipi": "IPI", "st": "ST", "variacao": "Var. %",
            },
        )
        self.tabela_mensal.resizeColumnsToContents()

    def _render_fornecedores(self) -> None:
        ranking = self.analisador.fornecedores(self.df_atual)
        termo = self.txt_busca.text().strip().lower()
        if termo and not ranking.empty:
            ranking = ranking[
                ranking["emit_nome"].fillna("").astype(str).str.lower()
                .str.contains(termo, regex=False)
                | ranking["emit_cnpj"].fillna("").astype(str)
                .str.contains(termo, regex=False)
            ]

        rotulo = self.analisador.rotulo_contraparte(self.papel_atual)
        self.lbl_busca.setText(f"Buscar {rotulo.lower()}")

        colunas = [
            "emit_nome", "emit_cnpj", "emit_uf", "notas", "valor",
            "ticket_medio", "participacao", "acumulado", "classe",
        ]
        dados = ranking[colunas] if not ranking.empty else ranking
        self.modelo_fornecedores.atualizar(
            dados,
            formatadores={
                "notas": lambda v: num(v),
                "valor": brl,
                "ticket_medio": brl,
                "participacao": lambda v: pct(v, 2),
                "acumulado": lambda v: pct(v, 2),
            },
            alinhamentos={
                "emit_nome": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "emit_cnpj": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "emit_uf": Qt.AlignmentFlag.AlignCenter,
                "notas": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "valor": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "ticket_medio": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "participacao": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "acumulado": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "classe": Qt.AlignmentFlag.AlignCenter,
            },
            cabecalhos={
                "emit_nome": rotulo, "emit_cnpj": "CNPJ/CPF", "emit_uf": "UF",
                "notas": "Notas", "valor": "Valor",
                "ticket_medio": "Ticket médio", "participacao": "Part. %",
                "acumulado": "Acum. %", "classe": "Classe",
            },
        )
        self.tabela_fornecedores.resizeColumnsToContents()
        self.tabela_fornecedores.setColumnWidth(
            0, max(260, self.tabela_fornecedores.columnWidth(0))
        )

        if ranking.empty:
            self.lbl_resumo_fornecedores.setText("")
        else:
            classe_a = ranking[ranking["classe"] == "A"]
            self.lbl_resumo_fornecedores.setText(
                f"{len(ranking)} {rotulo.lower()}(es) • "
                f"Classe A: {len(classe_a)} "
                f"({pct(classe_a['participacao'].sum(), 1)} do valor) • "
                f"Top 5 concentram "
                f"{pct(ranking.head(5)['participacao'].sum(), 1)}"
            )

    def _render_notas(self) -> None:
        if self.df_atual.empty:
            self.df_notas = self.df_atual
        else:
            self.df_notas = (
                self.df_atual.sort_values("data_emissao", ascending=False)
                .head(3000)
                .reset_index(drop=True)
            )

        colunas = [
            "data_emissao", "numero", "serie", "papel", "contraparte_nome",
            "contraparte_doc", "valor_total", "valor_icms", "status", "arquivo",
        ]
        dados = (
            self.df_notas[colunas] if not self.df_notas.empty else self.df_notas
        )

        rotulo = self.analisador.rotulo_contraparte(self.papel_atual)
        self.modelo_notas.atualizar(
            dados,
            formatadores={
                "valor_total": brl,
                "valor_icms": brl,
                "arquivo": nome_arquivo,
            },
            alinhamentos={
                "data_emissao": Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter,
                "numero": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "serie": Qt.AlignmentFlag.AlignCenter,
                "papel": Qt.AlignmentFlag.AlignCenter,
                "contraparte_nome": Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter,
                "contraparte_doc": Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter,
                "valor_total": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "valor_icms": Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter,
                "status": Qt.AlignmentFlag.AlignCenter,
                "arquivo": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            },
            cabecalhos={
                "data_emissao": "Emissão", "numero": "Nº", "serie": "Série",
                "papel": "Papel", "contraparte_nome": rotulo,
                "contraparte_doc": "CNPJ/CPF", "valor_total": "Valor",
                "valor_icms": "ICMS", "status": "Status", "arquivo": "Arquivo",
            },
        )
        self.tabela_notas.resizeColumnsToContents()
        self.tabela_notas.setColumnWidth(
            4, max(240, self.tabela_notas.columnWidth(4))
        )

    def _render_alertas(self) -> None:
        alertas = pd.DataFrame(self.analisador.alertas(self.df_atual))
        if alertas.empty:
            alertas = pd.DataFrame(columns=["tipo", "descricao", "qtd"])
        self.modelo_alertas.atualizar(
            alertas,
            formatadores={"qtd": lambda v: num(v)},
            alinhamentos={
                "tipo": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "descricao": Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter,
                "qtd": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            },
            cabecalhos={
                "tipo": "Tipo", "descricao": "Descrição", "qtd": "Ocorrências",
            },
        )
        self.tabela_alertas.resizeColumnsToContents()
        self.tabela_alertas.setColumnWidth(
            1, max(420, self.tabela_alertas.columnWidth(1))
        )

    @Slot(QModelIndex)
    def _abrir_xml_selecionado(self, indice: QModelIndex) -> None:
        caminho = self.modelo_notas.valor_bruto(indice.row(), "arquivo")
        if vazio(caminho):
            return
        destino = Path(str(caminho))
        if not destino.exists():
            candidatos = list(
                Path(self.txt_pasta.text().strip() or ".").rglob(destino.name)
            )
            if not candidatos:
                QMessageBox.information(
                    self, "Arquivo não encontrado",
                    f"{destino.name} não está mais na pasta selecionada.",
                )
                return
            destino = candidatos[0]
        self.abrir_arquivo(destino)

    # ------------------------------------------------------------------ #
    # diagnóstico
    # ------------------------------------------------------------------ #
    @Slot()
    def _mostrar_diagnostico(self) -> None:
        self._seguro("gerar diagnóstico", self._montar_diagnostico)

    def _montar_diagnostico(self) -> None:
        texto_pasta = self.txt_pasta.text().strip()
        pasta = Path(texto_pasta) if texto_pasta else None

        linhas: list[str] = [
            "DIAGNÓSTICO — Analisador de NF-e",
            f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
            "",
            "== EMPRESA ANALISADA ==",
            f"CNPJ ativo: "
            f"{config.formatar_doc(self.analisador.cnpj_empresa) or '(não configurado)'}",
            f"Empresas cadastradas: {len(config.listar_cnpjs())}",
        ]
        for registro in config.listar_cnpjs():
            linhas.append(f"  - {config.rotulo_doc(registro['cnpj'])}")

        linhas += [
            "",
            "== ORIGEM DOS ARQUIVOS ==",
            f"Campo de pasta: {texto_pasta or '(vazio)'}",
        ]

        if pasta is None:
            linhas.append("Situação: nenhuma pasta informada.")
            xmls = 0
        elif not pasta.is_dir():
            linhas.append("Situação: a pasta informada NÃO existe.")
            xmls = 0
        else:
            xmls = self._contar_xmls(pasta)
            linhas.append("Situação: pasta válida.")
            linhas.append(f"XMLs encontrados: {xmls}")

        notas = self.analisador.notas(incluir_canceladas=True)
        itens = self.analisador.itens()
        resumo = self.analisador.resumo_papeis(notas)

        linhas += [
            "",
            "== BANCO LOCAL ==",
            f"Arquivo: {config.ARQ_BANCO}",
            f"Notas na tabela 'notas': {len(notas)}",
            f"Registros na tabela 'itens': {len(itens)}",
        ]
        if not notas.empty:
            linhas.append(
                f"Por status: {notas['status'].value_counts().to_dict()}"
            )
            linhas.append(
                f"Por papel: compras={resumo[PAPEL_COMPRA]}, "
                f"vendas={resumo[PAPEL_VENDA]}, "
                f"terceiros={resumo[PAPEL_TERCEIRO]}, "
                f"sem papel={resumo[PAPEL_INDEFINIDO]}"
            )
            linhas.append("")
            linhas.append("Primeiras 3 notas (emitente -> destinatário):")
            for _, linha in notas.head(3).iterrows():
                linhas.append(
                    f"  nNF {linha['numero']} | emit {linha['emit_cnpj']} "
                    f"({linha['emit_nome']}) -> dest {linha['dest_cnpj']} "
                    f"({linha['dest_nome']}) | papel: {linha['papel']}"
                )

        linhas += ["", "== CATÁLOGO DE PRODUTOS =="]
        try:
            itens_filtrados = self.analisador.itens(self.df_atual["chave"])
            contexto = motor_produtos.itens_com_contexto(
                itens_filtrados, self.df_atual
            )
            catalogo = motor_produtos.agregar_catalogo(contexto)
            resumo_cat = motor_produtos.resumo_catalogo(catalogo)
            linhas += [
                f"Produtos no catálogo: {resumo_cat['produtos']}",
                f"Comprados de 2+ fornecedores: {resumo_cat['multi_fornecedor']}",
                f"Sem NCM informado: {resumo_cat['sem_ncm']}",
                f"Valor total dos itens: {brl(resumo_cat['valor_total'])}",
                f"Itens com contexto de nota: {len(contexto)}",
            ]
        except Exception as exc:  # noqa: BLE001
            linhas.append(f"Falha ao calcular o catálogo: {exc}")

        filtros = self._filtros()
        linhas += [
            "",
            "== FILTRO ATUAL ==",
            f"Filtros: {filtros}",
            f"Notas após filtro: {len(self.df_atual)}",
            f"Valor total após filtro: "
            f"{brl(self.analisador.kpis(self.df_atual)['valor_total'])}",
        ]
        if self.df_atual.empty and len(notas) > 0:
            if not self.analisador.cnpj_empresa:
                linhas.append(
                    "DIAGNÓSTICO: nenhum CNPJ configurado. Cadastre a empresa "
                    "para classificar as notas em compras e vendas."
                )
            elif filtros["papel"] == PAPEL_COMPRA and resumo[PAPEL_COMPRA] == 0:
                linhas.append(
                    "DIAGNÓSTICO: não há notas de compra para este CNPJ. "
                    "Confira se o CNPJ correto está selecionado."
                )
            else:
                linhas.append(
                    "DIAGNÓSTICO: o filtro de papel/ano/mês está zerando o "
                    "resultado."
                )

        linhas += [
            "",
            "== AMBIENTE ==",
            f"Python: {platform.python_version()}",
            f"PySide6: {self._versao_pyside()}",
            f"pandas: {pd.__version__}",
            f"analyzer.py com invalidar_cache: "
            f"{hasattr(self.analisador, 'invalidar_cache')}",
            f"Sistema: {platform.platform()}",
            f"Log: {ARQ_LOG}",
        ]

        conteudo = "\n".join(linhas)
        ARQ_DIAGNOSTICO.write_text(conteudo, encoding="utf-8")
        self.log.info("Diagnóstico gerado em %s", ARQ_DIAGNOSTICO)

        caixa = QMessageBox(self)
        caixa.setIcon(QMessageBox.Icon.Information)
        caixa.setWindowTitle("Diagnóstico")
        caixa.setText("Diagnóstico gerado.")
        caixa.setInformativeText(f"Arquivo salvo em:\n{ARQ_DIAGNOSTICO}")
        caixa.setDetailedText(conteudo)
        caixa.exec()

        self.status_janela.setText(f"Diagnóstico salvo em {ARQ_DIAGNOSTICO}")

    # ------------------------------------------------------------------ #
    # gráficos
    # ------------------------------------------------------------------ #
    def _grafico_mensal(self):
        return graficos.grafico_mensal(self.analisador.mensal(self.df_atual))

    def _grafico_fornecedores(self):
        return graficos.grafico_fornecedores(
            self.analisador.fornecedores(self.df_atual)
        )

    def _grafico_pareto(self):
        return graficos.grafico_pareto(
            self.analisador.fornecedores(self.df_atual)
        )

    def _grafico_participacao(self):
        return graficos.grafico_participacao(
            self.analisador.fornecedores(self.df_atual)
        )

    def _grafico_empilhado(self):
        return graficos.grafico_empilhado(
            self.analisador.serie_fornecedor_mes(self.df_atual)
        )

    def _grafico_ticket(self):
        return graficos.grafico_ticket(self.analisador.mensal(self.df_atual))

    def _grafico_impostos(self):
        return graficos.grafico_impostos(self.analisador.mensal(self.df_atual))

    def _grafico_top_produtos(self):
        return graficos.grafico_top_produtos(self.catalogo, 12)

    def _limpar_area_grafico(self) -> None:
        if self.canvas is not None:
            self.canvas.setParent(None)
            self.canvas.deleteLater()
            self.canvas = None
        if self.toolbar is not None:
            self.toolbar.setParent(None)
            self.toolbar.deleteLater()
            self.toolbar = None
        plt.close("all")
        self.figura_atual = None

    @Slot()
    def _desenhar_grafico(self) -> None:
        if not hasattr(self, "area_grafico"):
            return
        if self.abas.currentIndex() != self.INDICE_GRAFICOS:
            return

        self._limpar_area_grafico()
        fabrica = self.graficos_disponiveis.get(self.cmb_grafico.currentText())
        if fabrica is None:
            return

        try:
            self.figura_atual = fabrica()
        except Exception:  # noqa: BLE001
            self.log.error("Erro ao gerar gráfico:\n%s",
                           traceback.format_exc())
            return

        self.canvas = FigureCanvasQTAgg(self.figura_atual)
        self.toolbar = NavigationToolbar2QT(self.canvas, self.area_grafico)
        self.layout_grafico.addWidget(self.toolbar)
        self.layout_grafico.addWidget(self.canvas, 1)
        self.canvas.draw_idle()

    @Slot(int)
    def _ao_trocar_aba(self, indice: int) -> None:
        if indice == self.INDICE_GRAFICOS:
            self._desenhar_grafico()

    @Slot()
    def _salvar_imagem(self) -> None:
        if self.figura_atual is None:
            QMessageBox.information(
                self, "Sem gráfico",
                "Gere um gráfico antes de salvar a imagem.",
            )
            return
        destino, _ = QFileDialog.getSaveFileName(
            self, "Salvar gráfico como imagem",
            str(config.PASTA_RELATORIOS / "grafico.png"),
            "Imagem PNG (*.png);;PDF (*.pdf);;SVG (*.svg)",
        )
        if not destino:
            return
        try:
            self.figura_atual.savefig(destino, dpi=200, bbox_inches="tight")
            self.status_janela.setText(f"Imagem salva em {destino}")
        except Exception as exc:  # noqa: BLE001
            self.log.error("Erro ao salvar imagem: %s", exc)
            QMessageBox.critical(self, "Erro ao salvar", str(exc))

    # ------------------------------------------------------------------ #
    # relatórios
    # ------------------------------------------------------------------ #
    def _titulo_relatorio(self) -> str:
        titulos = {
            PAPEL_COMPRA: "Relatório de Compras — NF-e",
            PAPEL_VENDA: "Relatório de Vendas — NF-e",
        }
        return titulos.get(self.papel_atual, "Relatório de NF-e")

    def _nome_arquivo(self, extensao: str) -> Path:
        filtros = self._filtros()
        partes = ["relatorio_nfe"]
        if filtros["papel"]:
            partes.append(filtros["papel"].lower())
        if filtros["ano"]:
            partes.append(str(filtros["ano"]))
        if filtros["mes"]:
            partes.append(f"{filtros['mes']:02d}")
        partes.append(datetime.now().strftime("%Y%m%d_%H%M"))
        return config.PASTA_RELATORIOS / ("_".join(partes) + extensao)

    def _abas_relatorio(self) -> dict[str, pd.DataFrame]:
        mensal = self.analisador.mensal(self.df_atual)
        contrapartes = self.analisador.fornecedores(self.df_atual)
        chaves = self.df_atual["chave"] if not self.df_atual.empty else []
        itens = (
            self.analisador.itens(chaves)
            if not self.df_atual.empty else pd.DataFrame()
        )
        notas = self.df_atual.drop(columns=["duplicatas"], errors="ignore")
        alertas = pd.DataFrame(self.analisador.alertas(self.df_atual))

        abas: dict[str, pd.DataFrame] = {
            "Mensal": mensal,
            "Contrapartes": contrapartes,
            "Notas": notas,
            "Itens": itens,
            "Alertas": alertas,
        }
        if self.catalogo is not None and not self.catalogo.empty:
            abas["Produtos"] = self.catalogo.drop(
                columns=["grupo"], errors="ignore"
            )
        return abas

    @Slot()
    def _gerar_excel(self) -> None:
        if self.df_atual.empty:
            QMessageBox.information(
                self, "Sem dados",
                "Nenhuma nota disponível com os filtros atuais.",
            )
            return
        destino = self._nome_arquivo(".xlsx")
        try:
            relatorios.gerar_excel(destino, self._abas_relatorio())
            self.log.info("Excel gerado: %s", destino)
            self.status_janela.setText(f"Excel gerado: {destino}")
            resposta = QMessageBox.question(
                self, "Excel gerado",
                f"Arquivo criado em:\n{destino}\n\nDeseja abrir agora?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resposta == QMessageBox.StandardButton.Yes:
                self.abrir_arquivo(destino)
        except Exception as exc:  # noqa: BLE001
            self.log.error("Erro ao gerar Excel:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Erro ao gerar Excel", str(exc))

    @Slot()
    def _gerar_pdf(self) -> None:
        if self.df_atual.empty:
            QMessageBox.information(
                self, "Sem dados",
                "Nenhuma nota disponível com os filtros atuais.",
            )
            return
        destino = self._nome_arquivo(".pdf")
        kpis = self.analisador.kpis(self.df_atual)
        try:
            relatorios.gerar_pdf(
                destino,
                titulo=self._titulo_relatorio(),
                periodo=kpis["periodo"],
                pasta_origem=self.txt_pasta.text().strip(),
                kpis=kpis,
                mensal=self.analisador.mensal(self.df_atual),
                fornecedores=self.analisador.fornecedores(self.df_atual),
                alertas=self.analisador.alertas(self.df_atual),
                observacoes=[
                    "O papel de cada nota (compra, venda ou terceiro) é "
                    "definido pelo CNPJ analisado, não pelo campo tpNF do XML.",
                    "Empresa enquadrada como MEI: não há apuração de crédito de "
                    "ICMS, IPI, PIS ou COFINS, portanto os tributos destacados "
                    "compõem o custo de aquisição.",
                    "Notas canceladas, denegadas ou sem protocolo não entram nos "
                    "totais, salvo marcação explícita no filtro.",
                ],
            )
            self.log.info("PDF gerado: %s", destino)
            self.status_janela.setText(f"PDF gerado: {destino}")
            resposta = QMessageBox.question(
                self, "PDF gerado",
                f"Arquivo criado em:\n{destino}\n\nDeseja abrir agora?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resposta == QMessageBox.StandardButton.Yes:
                self.abrir_arquivo(destino)
        except Exception as exc:  # noqa: BLE001
            self.log.error("Erro ao gerar PDF:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Erro ao gerar PDF", str(exc))

    @staticmethod
    def abrir_arquivo(caminho: Path) -> None:
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(caminho))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(caminho)])
            else:
                subprocess.Popen(["xdg-open", str(caminho)])
        except OSError as exc:
            QMessageBox.warning(None, "Não foi possível abrir", str(exc))


def main() -> int:
    aplicacao = QApplication(sys.argv)
    aplicacao.setApplicationName("Analisador de NF-e")
    aplicacao.setStyle("Fusion")

    try:
        aplicacao.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except (AttributeError, TypeError):
        pass
    aplicacao.setPalette(paleta_clara())
    aplicacao.setStyleSheet(ESTILO)

    logger = configurar_log()
    instalar_excepthook(logger)

    janela = JanelaPrincipal()
    janela.show()
    return aplicacao.exec()


if __name__ == "__main__":
    sys.exit(main())
