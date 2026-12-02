"""Geração dos relatórios em Excel e PDF."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from . import charts as graficos

COR_CABECALHO = "1F4E79"
COR_ZEBRA = "F2F6FA"


def moeda(valor: float) -> str:
    texto = f"{valor:,.2f}".replace(
        ",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def numero(valor: float, casas: int = 0) -> str:
    formato = f"{{:,.{casas}f}}"
    return formato.format(valor).replace(",", "X").replace(".", ",").replace("X", ".")


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def gerar_excel(caminho: Path, abas: dict[str, pd.DataFrame]) -> Path:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho, engine="openpyxl") as escritor:
        for nome, df in abas.items():
            dados = df if df is not None and not df.empty else pd.DataFrame(
                {"info": ["Sem dados"]})
            dados.to_excel(escritor, sheet_name=nome[:31], index=False)

    _estilizar_excel(caminho)
    return caminho


def _estilizar_excel(caminho: Path) -> None:
    from openpyxl import load_workbook

    wb = load_workbook(caminho)
    fonte_cabecalho = Font(bold=True, color="FFFFFF", size=10)
    fundo_cabecalho = PatternFill("solid", fgColor=COR_CABECALHO)
    fundo_zebra = PatternFill("solid", fgColor=COR_ZEBRA)
    borda = Border(bottom=Side(style="thin", color="D9D9D9"))

    for aba in wb.worksheets:
        aba.freeze_panes = "A2"
        if aba.max_column < 1 or aba.max_row < 1:
            continue
        aba.auto_filter.ref = aba.dimensions

        for celula in aba[1]:
            celula.font = fonte_cabecalho
            celula.fill = fundo_cabecalho
            celula.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True)
        aba.row_dimensions[1].height = 26

        for indice_linha, linha in enumerate(aba.iter_rows(min_row=2), start=2):
            if indice_linha % 2 == 0:
                for celula in linha:
                    celula.fill = fundo_zebra
                    celula.border = borda

        for indice_coluna, coluna in enumerate(aba.iter_cols(min_row=2, max_row=min(aba.max_row, 300))):
            if not coluna:
                continue
            letra = get_column_letter(indice_coluna + 1)
            if isinstance(coluna[0].value, (int, float)):
                for celula in aba[letra][1:]:
                    celula.number_format = '#,##0.00'
            largura = max(
                (len(str(c.value)) for c in coluna if c.value is not None), default=10
            )
            aba.column_dimensions[letra].width = min(max(12, largura + 4), 46)

    wb.save(caminho)


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _tabela_padrao(dados: list[list[str]], larguras: list[float] | None = None) -> Table:
    tabela = Table(dados, colWidths=larguras, repeatRows=1, hAlign="LEFT")
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + COR_CABECALHO)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("ALIGN", (1, 0), (-1, 0), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#" + COR_ZEBRA)]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D0D7DE")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return tabela


def _imagem(fig, largura_mm: float = 172) -> Image:
    buffer = graficos.figura_para_png(fig)
    largura = largura_mm * mm
    altura = largura * (fig.get_size_inches()[1] / fig.get_size_inches()[0])
    return Image(buffer, width=largura, height=altura)


def gerar_pdf(caminho: Path, *, titulo: str, periodo: str, pasta_origem: str,
              kpis: dict, mensal: pd.DataFrame, fornecedores: pd.DataFrame,
              alertas: list[dict], observacoes: list[str] | None = None) -> Path:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    estilos = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle(
        "Titulo", parent=estilos["Title"], fontSize=18,
        textColor=colors.HexColor("#" + COR_CABECALHO), spaceAfter=2,
    )
    estilo_sub = ParagraphStyle(
        "Sub", parent=estilos["Normal"], fontSize=9.5,
        textColor=colors.HexColor("#5A6B7B"), spaceAfter=10,
    )
    estilo_secao = ParagraphStyle(
        "Secao", parent=estilos["Heading2"], fontSize=12,
        textColor=colors.HexColor("#" + COR_CABECALHO), spaceBefore=12, spaceAfter=6,
    )
    estilo_corpo = ParagraphStyle(
        "Corpo", parent=estilos["Normal"], fontSize=9, leading=13,
    )

    documento = SimpleDocTemplate(
        str(caminho), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=titulo, author="Analisador de NF-e",
    )

    historia: list = [
        Paragraph(titulo, estilo_titulo),
        Paragraph(
            f"Período analisado: <b>{periodo}</b> &nbsp;|&nbsp; "
            f"Fonte: {pasta_origem} &nbsp;|&nbsp; "
            f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            estilo_sub,
        ),
    ]

    # ---------------- KPIs ----------------
    historia.append(Paragraph("Indicadores gerais", estilo_secao))
    dados_kpi = [
        ["Indicador", "Valor"],
        ["Valor total das compras", moeda(kpis["valor_total"])],
        ["Quantidade de notas", numero(kpis["notas"])],
        ["Fornecedores distintos", numero(kpis["fornecedores"])],
        ["Itens movimentados", numero(kpis["itens"])],
        ["Ticket médio por nota", moeda(kpis["ticket_medio"])],
        ["Crédito de ICMS destacado", moeda(kpis["credito_icms"])],
        ["Crédito de IPI destacado", moeda(kpis["credito_ipi"])],
        ["PIS + COFINS destacados", moeda(kpis["credito_pis_cofins"])],
        ["Substituição tributária (ST)", moeda(kpis["st"])],
        ["Frete total", moeda(kpis["frete"])],
        ["Maior fornecedor", str(kpis["maior_fornecedor"])],
    ]
    historia.append(_tabela_padrao(dados_kpi, [100 * mm, 72 * mm]))

    # ---------------- Mensal ----------------
    historia.append(Paragraph("Evolução mensal", estilo_secao))
    if not mensal.empty:
        dados_mensal = [["Mês", "Notas", "Valor", "Ticket médio", "Var. %"]]
        for _, linha in mensal.iterrows():
            variacao = "" if pd.isna(
                linha["variacao"]) else f"{linha['variacao']:.1f}%".replace(".", ",")
            dados_mensal.append([
                linha["rotulo"], numero(linha["notas"]), moeda(linha["valor"]),
                moeda(linha["ticket_medio"]), variacao,
            ])
        historia.append(_tabela_padrao(
            dados_mensal, [34 * mm, 24 * mm, 46 * mm, 46 * mm, 22 * mm]))
        fig_mensal = graficos.grafico_mensal(mensal)
        historia.append(Spacer(1, 6))
        historia.append(_imagem(fig_mensal))
        plt.close(fig_mensal)
    else:
        historia.append(
            Paragraph("Sem dados no período selecionado.", estilo_corpo))

    historia.append(PageBreak())

    # ---------------- Fornecedores ----------------
    historia.append(Paragraph("Principais fornecedores", estilo_secao))
    if not fornecedores.empty:
        dados_forn = [["Fornecedor", "CNPJ", "UF",
                       "Notas", "Valor", "Part. %", "Classe"]]
        for _, linha in fornecedores.head(20).iterrows():
            nome = str(linha["emit_nome"])
            dados_forn.append([
                nome if len(nome) <= 34 else nome[:32] + "…",
                str(linha["emit_cnpj"] or ""), str(linha["emit_uf"] or ""),
                numero(linha["notas"]), moeda(linha["valor"]),
                f"{linha['participacao']:.1f}%".replace(
                    ".", ","), linha["classe"],
            ])
        historia.append(_tabela_padrao(
            dados_forn, [62 * mm, 32 * mm, 12 * mm,
                         15 * mm, 32 * mm, 16 * mm, 14 * mm]
        ))
        fig_forn = graficos.grafico_fornecedores(fornecedores, 12)
        historia.append(Spacer(1, 6))
        historia.append(_imagem(fig_forn))
        plt.close(fig_forn)

        fig_pareto = graficos.grafico_pareto(fornecedores, 12)
        historia.append(Spacer(1, 6))
        historia.append(_imagem(fig_pareto))
        plt.close(fig_pareto)
    else:
        historia.append(
            Paragraph("Sem fornecedores no período selecionado.", estilo_corpo))

    # ---------------- Alertas ----------------
    if alertas:
        historia.append(Paragraph("Pontos de atenção", estilo_secao))
        dados_alerta = [["Tipo", "Descrição", "Ocorrências"]]
        for alerta in alertas:
            dados_alerta.append([
                str(alerta.get("tipo", "")), str(alerta.get("descricao", "")),
                numero(alerta.get("qtd", 0)),
            ])
        historia.append(_tabela_padrao(
            dados_alerta, [52 * mm, 100 * mm, 20 * mm]))

    if observacoes:
        historia.append(Spacer(1, 8))
        for nota in observacoes:
            historia.append(Paragraph(f"• {nota}", estilo_corpo))

    def _rodape(tela, doc):
        tela.saveState()
        tela.setFont("Helvetica", 7.5)
        tela.setFillColor(colors.HexColor("#7A8794"))
        tela.drawString(
            18 * mm, 10 * mm, "Relatório gerado automaticamente pelo Analisador de NF-e")
        tela.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Página {doc.page}")
        tela.restoreState()

    documento.build(historia, onFirstPage=_rodape, onLaterPages=_rodape)
    return caminho
