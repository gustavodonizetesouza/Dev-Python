"""Gráficos matplotlib reutilizados pela tela e pelo PDF."""
from __future__ import annotations

import io

import matplotlib.pyplot as plt
import pandas as pd

COR_PRIMARIA = "#1F4E79"
COR_SECUNDARIA = "#2E86AB"
COR_ALERTA = "#C0504D"
COR_NEUTRA = "#9AA5B1"
PALETA = ["#1F4E79", "#2E86AB", "#5BA3C7", "#8CC1DC", "#E8A33D",
          "#C0504D", "#6B8E23", "#7F7F7F", "#B7D7E8", "#A0522D"]


def _fig(largura: float = 8.6, altura: float = 4.4):
    fig, ax = plt.subplots(figsize=(largura, altura), dpi=110)
    ax.spines[["top", "right"]].set_visible(False)
    return fig, ax


def _milhar(valor, _pos=None) -> str:
    if abs(valor) >= 1_000_000:
        return f"{valor / 1_000_000:.1f}M".replace(".", ",")
    if abs(valor) >= 1_000:
        return f"{valor / 1_000:.0f}k"
    return f"{valor:.0f}"


def _vazio(ax, mensagem: str = "Sem dados para os filtros atuais"):
    ax.text(0.5, 0.5, mensagem, ha="center",
            va="center", fontsize=11, color=COR_NEUTRA)
    ax.axis("off")


def grafico_mensal(mensal: pd.DataFrame):
    """Barras do total mensal + linha de acumulado."""
    fig, ax = _fig()
    if mensal.empty:
        _vazio(ax)
        return fig

    ax.bar(mensal["rotulo"], mensal["valor"],
           color=COR_PRIMARIA, width=0.6, label="Total do mês")
    ax.set_ylabel("Valor (R$)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    ax.tick_params(axis="x", rotation=45)
    ax.set_title("Compras por mês", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")

    eixo2 = ax.twinx()
    eixo2.plot(mensal["rotulo"], mensal["acumulado"], color=COR_ALERTA, marker="o",
               linewidth=2, markersize=4, label="Acumulado")
    eixo2.set_ylabel("Acumulado (R$)")
    eixo2.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    eixo2.spines[["top"]].set_visible(False)

    linhas = ax.get_legend_handles_labels(
    )[0] + eixo2.get_legend_handles_labels()[0]
    rotulos = ax.get_legend_handles_labels(
    )[1] + eixo2.get_legend_handles_labels()[1]
    ax.legend(linhas, rotulos, loc="upper left", frameon=False, fontsize=9)
    fig.tight_layout()
    return fig


def grafico_fornecedores(ranking: pd.DataFrame, n: int = 10):
    """Top N fornecedores por valor."""
    fig, ax = _fig(altura=4.8)
    if ranking.empty:
        _vazio(ax)
        return fig

    dados = ranking.head(n).sort_values("valor")
    nomes = [
        (nome if len(str(nome)) <= 28 else str(nome)[:26] + "…")
        for nome in dados["emit_nome"].tolist()
    ]
    barras = ax.barh(nomes, dados["valor"], color=COR_SECUNDARIA)
    ax.set_xlabel("Valor (R$)")
    ax.xaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    ax.set_title(f"Top {len(dados)} fornecedores por valor", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    for barra, valor in zip(barras, dados["valor"]):
        ax.text(valor, barra.get_y() + barra.get_height() / 2,
                f" {_milhar(valor)}", va="center", fontsize=8.5, color="#333333")
    fig.tight_layout()
    return fig


def grafico_pareto(ranking: pd.DataFrame, n: int = 15):
    """Curva ABC: barras de valor + percentual acumulado."""
    fig, ax = _fig()
    if ranking.empty:
        _vazio(ax)
        return fig

    dados = ranking.head(n)
    posicoes = range(len(dados))
    ax.bar(posicoes, dados["valor"], color=COR_PRIMARIA, width=0.65)
    ax.set_xticks(list(posicoes))
    ax.set_xticklabels([str(v)[:12] for v in dados["emit_nome"]],
                       rotation=60, ha="right", fontsize=8)
    ax.set_ylabel("Valor (R$)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))

    eixo2 = ax.twinx()
    eixo2.plot(posicoes, dados["acumulado"], color=COR_ALERTA,
               marker="o", linewidth=2, markersize=4)
    eixo2.set_ylabel("Acumulado (%)")
    eixo2.set_ylim(0, 105)
    eixo2.axhline(80, color=COR_NEUTRA, linestyle="--", linewidth=1)
    eixo2.spines[["top"]].set_visible(False)

    ax.set_title("Curva ABC de fornecedores (Pareto)", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    fig.tight_layout()
    return fig


def grafico_participacao(ranking: pd.DataFrame, n: int = 7):
    """Participação dos principais fornecedores no total."""
    fig, ax = _fig(largura=7.4, altura=4.6)
    if ranking.empty:
        _vazio(ax)
        return fig

    dados = ranking.head(n).copy()
    resto = ranking["valor"].sum() - dados["valor"].sum()
    rotulos = [str(v)[:22] for v in dados["emit_nome"]]
    valores = dados["valor"].tolist()
    if resto > 0:
        rotulos.append("Demais fornecedores")
        valores.append(resto)

    ax.pie(valores, labels=rotulos, autopct="%1.1f%%", startangle=90,
           colors=(PALETA * 3)[:len(valores)],
           wedgeprops={"linewidth": 1, "edgecolor": "white"},
           textprops={"fontsize": 8.5})
    ax.set_title("Participação no valor total", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    fig.tight_layout()
    return fig


def grafico_empilhado(pivot: pd.DataFrame):
    """Evolução mensal por fornecedor (top N)."""
    fig, ax = _fig(altura=4.8)
    if pivot is None or pivot.empty:
        _vazio(ax)
        return fig

    pivot.plot(kind="bar", stacked=True, ax=ax, width=0.72,
               color=(PALETA * 3)[:len(pivot.columns)])
    ax.set_ylabel("Valor (R$)")
    ax.set_xlabel("")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    ax.tick_params(axis="x", rotation=45)
    ax.legend(fontsize=8, frameon=False, ncol=2, loc="upper left")
    ax.set_title("Evolução mensal por fornecedor", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    fig.tight_layout()
    return fig


def grafico_ticket(mensal: pd.DataFrame):
    """Ticket médio por mês."""
    fig, ax = _fig()
    if mensal.empty:
        _vazio(ax)
        return fig

    ax.plot(mensal["rotulo"], mensal["ticket_medio"], color=COR_SECUNDARIA,
            marker="o", linewidth=2)
    ax.fill_between(mensal["rotulo"], mensal["ticket_medio"],
                    color=COR_SECUNDARIA, alpha=0.15)
    ax.set_ylabel("Ticket médio (R$)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    ax.tick_params(axis="x", rotation=45)
    ax.set_title("Ticket médio por mês", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    fig.tight_layout()
    return fig


def grafico_impostos(mensal: pd.DataFrame):
    """ICMS, IPI e ST destacados por mês (crédito tributário)."""
    fig, ax = _fig()
    if mensal.empty:
        _vazio(ax)
        return fig

    largura = 0.26
    posicoes = range(len(mensal))
    ax.bar([p - largura for p in posicoes], mensal["icms"],
           width=largura, label="ICMS", color=COR_PRIMARIA)
    ax.bar(list(posicoes), mensal["ipi"],
           width=largura, label="IPI", color=COR_SECUNDARIA)
    ax.bar([p + largura for p in posicoes], mensal["st"],
           width=largura, label="ST", color=COR_ALERTA)
    ax.set_xticks(list(posicoes))
    ax.set_xticklabels(mensal["rotulo"], rotation=45, ha="right")
    ax.set_ylabel("Valor (R$)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(_milhar))
    ax.legend(frameon=False, fontsize=9)
    ax.set_title("Impostos destacados por mês", fontsize=13,
                 color=COR_PRIMARIA, loc="left", fontweight="bold")
    fig.tight_layout()
    return fig


def figura_para_png(fig) -> io.BytesIO:
    """Serializa a figura em PNG na memória (usado no PDF)."""
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=160, bbox_inches="tight")
    buffer.seek(0)
    return buffer
