"""Aba de Produtos: linha do produto extraída dos itens de XML.

Sem rateio de custo, sem vínculo de SKU e sem precificação nesta versão.
O fornecedor aparece apenas no painel de histórico de compras do produto.

Notas de implementação sobre a seleção:
  - `clicked` e `activated` são sinais do QTableView, não do modelo: sobrevivem
    a beginResetModel/endResetModel disparado por filtros e buscas.
  - `_reconectar_selecao()` refaz a ligação do QItemSelectionModel sempre que o
    objeto muda (defensivo, cobre troca de modelo e recriação interna do Qt).
  - `_linha_selecionada()` cai para `currentIndex()` quando `selectedRows()`
    vem vazio, evitando painel mudo por diferença de comportamento do tema.
  - Qualquer exceção no handler é exibida no painel e registrada no log da
    janela principal, em vez de morrer silenciosa no stderr.
"""
from __future__ import annotations

import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSplitter, QTableView, QVBoxLayout, QWidget,
)

from . import config
from . import produtos as motor
from . import reports as relatorios
from .ui_comum import ModeloTabela, brl, num, pct

FILTROS = {
    "Todos os produtos": None,
    "Comprados de 2+ fornecedores": "multi",
    "Sem NCM informado": "sem_ncm",
    "Sem compra há 90 dias": "parado",
    "Com variação de preço": "variou",
}

COLUNAS = [
    "grupo", "descricao", "ncm_rotulo", "unidade", "cfop", "compras",
    "fornecedores", "quantidade_total", "valor_total", "preco_medio",
    "preco_minimo", "preco_maximo", "ultimo_preco", "variacao_pct",
    "ultima_compra",
]

TEXTO_INICIAL = (
    "Selecione um produto na tabela acima para ver o histórico de compras, "
    "com fornecedor, nota, quantidade e valor unitário."
)


class AbaProdutos(QWidget):
    """Catálogo de produtos com o que veio no XML, sem tratamento de custo."""

    def __init__(self, janela):
        super().__init__()
        self.janela = janela
        self.repositorio = janela.repositorio

        self.df_itens = pd.DataFrame()
        self.catalogo = pd.DataFrame()
        self.catalogo_filtrado = pd.DataFrame()

        self.grupo_atual = ""
        self._selection_model = None

        self._montar()

    # ------------------------------------------------------------------ #
    # layout
    # ------------------------------------------------------------------ #
    def _montar(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        barra = QHBoxLayout()
        barra.setSpacing(8)

        barra.addWidget(QLabel("Buscar produto"))
        self.txt_busca = QLineEdit()
        self.txt_busca.setPlaceholderText(
            "Descrição, NCM ou código do fornecedor")
        self.txt_busca.setMaximumWidth(340)
        self.txt_busca.textChanged.connect(self._aplicar_filtros)
        barra.addWidget(self.txt_busca)

        barra.addWidget(QLabel("Mostrar"))
        self.cmb_filtro = QComboBox()
        self.cmb_filtro.addItems(list(FILTROS))
        self.cmb_filtro.setMinimumWidth(230)
        self.cmb_filtro.currentIndexChanged.connect(self._aplicar_filtros)
        barra.addWidget(self.cmb_filtro)

        barra.addStretch(1)

        self.btn_excel = QPushButton("Exportar Excel")
        self.btn_excel.clicked.connect(self._exportar)
        barra.addWidget(self.btn_excel)

        self.btn_pasta = QPushButton("Abrir relatórios")
        self.btn_pasta.clicked.connect(
            lambda: self.janela.abrir_arquivo(config.PASTA_RELATORIOS)
        )
        barra.addWidget(self.btn_pasta)

        layout.addLayout(barra)

        self.divisor = QSplitter(Qt.Orientation.Vertical)
        self.divisor.setChildrenCollapsible(False)
        self.divisor.setHandleWidth(8)

        self.modelo = ModeloTabela(
            colunas_cor=("variacao_pct",), aumento_ruim=True
        )
        self.tabela = QTableView()
        self.tabela.setModel(self.modelo)
        self.tabela.setAlternatingRowColors(True)
        self.tabela.setSelectionBehavior(
            QTableView.SelectionBehavior.SelectRows)
        self.tabela.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.tabela.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.tabela.setWordWrap(False)
        self.tabela.verticalHeader().setVisible(False)
        self.tabela.verticalHeader().setDefaultSectionSize(24)
        self.tabela.horizontalHeader().setHighlightSections(False)
        self.tabela.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        # Sinais de nível de view: não são perdidos em model reset.
        self.tabela.clicked.connect(self._ao_selecionar)
        self.tabela.activated.connect(self._ao_selecionar)
        self._reconectar_selecao()

        self.divisor.addWidget(self.tabela)

        painel = QFrame(objectName="cartao")
        painel.setMinimumHeight(200)
        interno = QVBoxLayout(painel)
        interno.setContentsMargins(12, 10, 12, 10)
        interno.setSpacing(6)

        cabecalho_painel = QLabel("Histórico de compras do produto")
        cabecalho_painel.setObjectName("secao")
        interno.addWidget(cabecalho_painel)

        self.lbl_detalhe = QLabel(TEXTO_INICIAL)
        self.lbl_detalhe.setObjectName("subtitulo")
        self.lbl_detalhe.setWordWrap(True)
        interno.addWidget(self.lbl_detalhe)

        self.modelo_historico = ModeloTabela(colunas_cor=(), aumento_ruim=True)
        self.tabela_historico = QTableView()
        self.tabela_historico.setModel(self.modelo_historico)
        self.tabela_historico.setAlternatingRowColors(True)
        self.tabela_historico.setSelectionBehavior(
            QTableView.SelectionBehavior.SelectRows
        )
        self.tabela_historico.setEditTriggers(
            QTableView.EditTrigger.NoEditTriggers
        )
        self.tabela_historico.setWordWrap(False)
        self.tabela_historico.verticalHeader().setVisible(False)
        self.tabela_historico.verticalHeader().setDefaultSectionSize(22)
        self.tabela_historico.horizontalHeader().setStretchLastSection(True)
        self.tabela_historico.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        interno.addWidget(self.tabela_historico, 1)

        self.divisor.addWidget(painel)
        self.divisor.setStretchFactor(0, 3)
        self.divisor.setStretchFactor(1, 2)
        self.divisor.setSizes([420, 240])
        layout.addWidget(self.divisor, 1)

        self.lbl_rodape = QLabel("")
        self.lbl_rodape.setObjectName("subtitulo")
        self.lbl_rodape.setWordWrap(True)
        layout.addWidget(self.lbl_rodape)

    # ------------------------------------------------------------------ #
    # seleção
    # ------------------------------------------------------------------ #
    def _reconectar_selecao(self) -> None:
        """Religa os sinais do QItemSelectionModel quando o objeto muda."""
        modelo_selecao = self.tabela.selectionModel()
        if modelo_selecao is None or modelo_selecao is self._selection_model:
            return
        try:
            modelo_selecao.selectionChanged.connect(self._ao_selecionar)
            modelo_selecao.currentRowChanged.connect(self._ao_selecionar)
        except (RuntimeError, TypeError):
            pass
        self._selection_model = modelo_selecao

    def _linha_selecionada(self) -> dict | None:
        """Linha atual da tabela principal, tolerante a variações do tema."""
        modelo_selecao = self.tabela.selectionModel()
        linha = None

        if modelo_selecao is not None:
            indices = modelo_selecao.selectedRows()
            if indices:
                linha = indices[0].row()

        if linha is None:
            atual = self.tabela.currentIndex()
            if atual.isValid():
                linha = atual.row()

        if linha is None:
            return None

        dados = self.modelo.linha(linha)
        return dados or None

    # ------------------------------------------------------------------ #
    # carga
    # ------------------------------------------------------------------ #
    def atualizar(self, notas: pd.DataFrame, papel: str = "") -> None:
        """Recalcula o catálogo a partir das notas filtradas pela janela."""
        if notas is None or notas.empty:
            self.df_itens = pd.DataFrame()
            self.catalogo = pd.DataFrame()
            self.catalogo_filtrado = pd.DataFrame()
            self.grupo_atual = ""
            self.modelo_historico.atualizar(pd.DataFrame())
            self.lbl_detalhe.setText(TEXTO_INICIAL)
            self._renderizar()
            return

        itens = self.janela.analisador.itens(notas["chave"].tolist())
        self.df_itens = motor.itens_com_contexto(itens, notas)
        self.catalogo = motor.agregar_catalogo(self.df_itens)
        self.grupo_atual = ""
        self._aplicar_filtros()

    def total_linhas(self) -> int:
        return int(len(self.catalogo_filtrado))

    # ------------------------------------------------------------------ #
    # filtros e render
    # ------------------------------------------------------------------ #
    @Slot()
    def _aplicar_filtros(self) -> None:
        df = self.catalogo
        if df is None or df.empty:
            self.catalogo_filtrado = pd.DataFrame()
            self._renderizar()
            return

        escolha = FILTROS.get(self.cmb_filtro.currentText())
        termo = self.txt_busca.text().strip().lower()

        filtrado = df
        if escolha == "multi":
            filtrado = filtrado[filtrado["fornecedores"] >= 2]
        elif escolha == "sem_ncm":
            filtrado = filtrado[
                filtrado["ncm"].fillna("").astype(str).str.len() < 8
            ]
        elif escolha == "parado":
            filtrado = filtrado[
                filtrado["dias_sem_compra"].notna()
                & (filtrado["dias_sem_compra"] >= 90)
            ]
        elif escolha == "variou":
            filtrado = filtrado[filtrado["variacao_pct"].notna()]

        if termo:
            mascara = (
                filtrado["descricao"].fillna("").str.lower()
                .str.contains(termo, regex=False)
                | filtrado["descricao_original"].fillna("").str.lower()
                .str.contains(termo, regex=False)
                | filtrado["ncm"].fillna("").astype(str)
                .str.contains(termo, regex=False)
            )
            filtrado = filtrado[mascara]

        self.catalogo_filtrado = filtrado.reset_index(drop=True)
        self._renderizar()

    def _renderizar(self) -> None:
        dados = self.catalogo_filtrado
        disponiveis = [c for c in COLUNAS if c in dados.columns]
        dados = (
            dados[disponiveis] if not dados.empty
            else pd.DataFrame(columns=disponiveis)
        )

        self.modelo.atualizar(
            dados,
            formatadores={
                "compras": lambda v: num(v),
                "fornecedores": lambda v: num(v),
                "quantidade_total": lambda v: num(v, 3),
                "valor_total": brl,
                "preco_medio": brl,
                "preco_minimo": brl,
                "preco_maximo": brl,
                "ultimo_preco": brl,
                "variacao_pct": lambda v: pct(v, 1),
            },
            alinhamentos={
                "grupo": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "descricao": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "ncm_rotulo": Qt.AlignmentFlag.AlignCenter,
                "unidade": Qt.AlignmentFlag.AlignCenter,
                "cfop": Qt.AlignmentFlag.AlignCenter,
                "ultima_compra": Qt.AlignmentFlag.AlignCenter,
            },
            cabecalhos={
                "descricao": "Produto",
                "ncm_rotulo": "NCM",
                "unidade": "Un.",
                "cfop": "CFOP",
                "compras": "Compras",
                "fornecedores": "Forn.",
                "quantidade_total": "Qtde total",
                "valor_total": "Valor total",
                "preco_medio": "Valor unit. médio",
                "preco_minimo": "Menor valor",
                "preco_maximo": "Maior valor",
                "ultimo_preco": "Últ. valor",
                "variacao_pct": "Variação",
                "ultima_compra": "Últ. compra",
            },
        )

        # Defensivo: cobre recriação interna do selection model.
        self._reconectar_selecao()

        if "grupo" in disponiveis:
            self.tabela.setColumnHidden(disponiveis.index("grupo"), True)

        self.tabela.resizeColumnsToContents()
        if "descricao" in disponiveis:
            coluna = disponiveis.index("descricao")
            self.tabela.setColumnWidth(
                coluna, max(320, self.tabela.columnWidth(coluna))
            )
        self._atualizar_rodape()

    def _atualizar_rodape(self) -> None:
        if self.catalogo is None or self.catalogo.empty:
            self.lbl_rodape.setText(
                "Nenhum produto encontrado. Importe XMLs de compra e confira "
                "o CNPJ da empresa na barra superior."
            )
            return

        resumo = motor.resumo_catalogo(self.catalogo)
        self.lbl_rodape.setText(
            f"{resumo['produtos']} produto(s) no catálogo • "
            f"{resumo['multi_fornecedor']} comprado(s) de 2 ou mais fornecedores"
            f" • {resumo['sem_ncm']} sem NCM informado • "
            f"Valor total dos itens: {brl(resumo['valor_total'])} • "
            f"Valores unitários exatamente como constam no XML, sem rateio."
        )

    # ------------------------------------------------------------------ #
    # histórico
    # ------------------------------------------------------------------ #
    @Slot()
    def _ao_selecionar(self, *_args) -> None:
        try:
            linha = self._linha_selecionada()
            if linha is None:
                return

            grupo = str(linha.get("grupo", "") or "")
            if not grupo:
                self.lbl_detalhe.setText(
                    "Não foi possível identificar o produto desta linha."
                )
                return

            if grupo == self.grupo_atual:
                return
            self.grupo_atual = grupo

            historico = motor.historico_produto(self.df_itens, grupo)
            self._mostrar_historico(linha, historico)

        except Exception:  # noqa: BLE001
            detalhe = traceback.format_exc()
            self.lbl_detalhe.setText(
                "Falha ao montar o histórico deste produto. "
                "Detalhes no log da aplicação."
            )
            try:
                self.janela.log.error(
                    "Falha no histórico da aba Produtos:\n%s", detalhe
                )
            except Exception:  # noqa: BLE001
                pass
            print(detalhe)

    def _mostrar_historico(self, linha: dict, historico: pd.DataFrame) -> None:
        if historico is None or historico.empty:
            self.modelo_historico.atualizar(pd.DataFrame())
            self.lbl_detalhe.setText(
                f"{linha.get('descricao', '')}  •  "
                f"{linha.get('ncm_rotulo', '')}  •  "
                f"unidade {linha.get('unidade', '')}  •  "
                "sem compras detalhadas para este produto no filtro atual."
            )
            return

        self.modelo_historico.atualizar(
            historico,
            formatadores={
                "Quantidade": lambda v: num(v, 3),
                "Valor unitário": brl,
                "Valor total": brl,
                "Desconto": brl,
                "Variação %": lambda v: pct(v, 1),
            },
            alinhamentos={
                "Data": Qt.AlignmentFlag.AlignCenter,
                "Nota": Qt.AlignmentFlag.AlignCenter,
                "CFOP": Qt.AlignmentFlag.AlignCenter,
                "Fornecedor": Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter,
            },
        )
        self.tabela_historico.resizeColumnsToContents()
        colunas = list(historico.columns)
        if "Fornecedor" in colunas:
            indice = colunas.index("Fornecedor")
            self.tabela_historico.setColumnWidth(
                indice, max(260, self.tabela_historico.columnWidth(indice))
            )

        self.lbl_detalhe.setText(
            f"{linha.get('descricao', '')}  •  "
            f"{linha.get('ncm_rotulo', '')}  •  "
            f"unidade {linha.get('unidade', '')}  •  "
            f"{linha.get('compras', 0)} compra(s) em "
            f"{linha.get('fornecedores', 0)} fornecedor(es)  •  "
            f"última compra {linha.get('ultima_compra', '')}  •  "
            f"{len(historico)} linha(s) no histórico"
        )

    # ------------------------------------------------------------------ #
    # exportação
    # ------------------------------------------------------------------ #
    @Slot()
    def _exportar(self) -> None:
        if self.catalogo_filtrado is None or self.catalogo_filtrado.empty:
            QMessageBox.information(
                self, "Sem dados",
                "Nenhum produto para exportar com o filtro atual.",
            )
            return

        destino: Path = config.PASTA_RELATORIOS / (
            "catalogo_produtos_"
            + datetime.now().strftime("%Y%m%d_%H%M")
            + ".xlsx"
        )

        produtos_export = self.catalogo_filtrado.drop(
            columns=["grupo"], errors="ignore"
        ).rename(columns={
            "descricao": "Produto",
            "descricao_original": "Descrição original",
            "ncm": "NCM",
            "ncm_rotulo": "NCM (rótulo)",
            "unidade": "Unidade",
            "cfop": "CFOP",
            "cst": "CST",
            "compras": "Compras",
            "fornecedores": "Fornecedores",
            "quantidade_total": "Quantidade total",
            "valor_total": "Valor total",
            "valor_desconto": "Desconto total",
            "preco_medio": "Valor unitário médio",
            "preco_minimo": "Menor valor unitário",
            "preco_maximo": "Maior valor unitário",
            "ultimo_preco": "Último valor unitário",
            "variacao_pct": "Variação %",
            "primeira_compra": "Primeira compra",
            "ultima_compra": "Última compra",
            "dias_sem_compra": "Dias sem compra",
        })

        abas: dict[str, pd.DataFrame] = {"Produtos": produtos_export}

        if self.df_itens is not None and not self.df_itens.empty:
            base = self.df_itens[[
                "fornecedor_nome", "nota_numero", "data_emissao", "cprod",
                "xprod", "ncm", "unidade", "quantidade", "valor_unitario",
                "valor_total", "valor_desconto", "cfop", "cst",
            ]].rename(columns={
                "fornecedor_nome": "Fornecedor",
                "nota_numero": "Nota",
                "data_emissao": "Data",
                "cprod": "Cód. fornecedor",
                "xprod": "Descrição original",
                "ncm": "NCM",
                "unidade": "Unidade",
                "quantidade": "Quantidade",
                "valor_unitario": "Valor unitário",
                "valor_total": "Valor total",
                "valor_desconto": "Desconto",
                "cfop": "CFOP",
                "cst": "CST",
            })
            abas["Compras por item"] = base

        try:
            relatorios.gerar_excel(destino, abas)
        except Exception:  # noqa: BLE001
            QMessageBox.critical(self, "Erro ao exportar",
                                 traceback.format_exc())
            return

        self.janela.status_janela.setText(f"Catálogo exportado: {destino}")
        resposta = QMessageBox.question(
            self, "Excel gerado",
            f"Arquivo criado em:\n{destino}\n\nDeseja abrir agora?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resposta == QMessageBox.StandardButton.Yes:
            self.janela.abrir_arquivo(Path(destino))
