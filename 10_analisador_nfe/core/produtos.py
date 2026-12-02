"""Catálogo de produtos derivado dos itens de XML (versão 1, sem precificação).

Escopo desta versão:
  - uma linha por produto, chave = NCM + descrição normalizada + unidade
  - valores unitários como vieram do XML (vUnCom), sem rateio de frete ou tributos
  - fornecedor aparece apenas no histórico de compras do produto, como informação
  - nenhum vínculo entre códigos de fornecedores diferentes

O motor de custo de aquisição e preço sugerido vive em módulo separado
(core/precificacao.py) quando o preço de venda entrar no escopo.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

import pandas as pd

NCM_NAO_INFORMADO = "NCM não informado"


# --------------------------------------------------------------------------- #
# normalização
# --------------------------------------------------------------------------- #
def normalizar_texto(valor) -> str:
    """Maiúsculas, sem acento, sem pontuação, espaços colapsados."""
    if valor is None:
        return ""
    texto = str(valor).upper().strip()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^A-Z0-9 ]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def normalizar_doc(valor) -> str:
    if valor is None:
        return ""
    return re.sub(r"\D", "", str(valor))


def normalizar_ncm(valor) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def normalizar_unidade(valor) -> str:
    texto = normalizar_texto(valor)
    return texto[:6] if texto else "UN"


def chave_produto(ncm, descricao, unidade) -> str:
    """Identidade automática do produto: NCM + descrição normalizada + unidade."""
    return f"{normalizar_ncm(ncm)}|{normalizar_texto(descricao)}|{normalizar_unidade(unidade)}"


def descricao_legivel(valor) -> str:
    """Descrição apresentável (evita caixa alta gritada do XML)."""
    if valor is None:
        return ""
    texto = re.sub(r"\s+", " ", str(valor)).strip()
    if texto.isupper() or texto.islower():
        return texto.title()
    return texto


def descricao_ncm(ncm) -> str:
    return normalizar_ncm(ncm) or NCM_NAO_INFORMADO


# --------------------------------------------------------------------------- #
# itens com contexto da nota
# --------------------------------------------------------------------------- #
def itens_com_contexto(itens: pd.DataFrame, notas: pd.DataFrame) -> pd.DataFrame:
    """Junta os itens com data, número e emitente da nota de origem.

    Nenhum valor é rateado: quantidade e valores permanecem exatamente como
    estão no XML do item.
    """
    colunas_produto = [
        "ncm", "descricao", "unidade", "cfop", "cst", "fornecedores",
        "compras", "quantidade_total", "valor_total", "valor_desconto",
        "preco_medio", "preco_minimo", "preco_maximo", "ultimo_preco",
        "variacao_pct", "primeira_compra", "ultima_compra", "dias_sem_compra",
        "ncm_rotulo", "grupo",
    ]
    if itens is None or itens.empty or notas is None or notas.empty:
        return pd.DataFrame(columns=colunas_produto)

    colunas_nota = ["chave", "numero",
                    "data_emissao", "emit_cnpj", "emit_nome"]
    disponiveis = [c for c in colunas_nota if c in notas.columns]
    base = notas[disponiveis].rename(columns={
        "numero": "nota_numero",
        "emit_cnpj": "fornecedor_doc",
        "emit_nome": "fornecedor_nome",
    })

    df = itens.merge(base, on="chave", how="inner")
    if df.empty:
        return pd.DataFrame(columns=colunas_produto)

    for campo in ("quantidade", "valor_unitario", "valor_total", "valor_desconto"):
        if campo not in df.columns:
            df[campo] = 0.0
        df[campo] = df[campo].fillna(0.0)

    df["data_emissao"] = df["data_emissao"].fillna("").astype(str)
    df["ncm_limpo"] = df["ncm"].map(normalizar_ncm)
    df["ncm_rotulo"] = df["ncm_limpo"].map(descricao_ncm)
    df["unidade"] = df["unidade"].map(normalizar_unidade)
    df["descricao"] = df["xprod"].map(descricao_legivel)
    df["descricao_original"] = df["xprod"].fillna("").astype(str)
    df["cfop"] = df["cfop"].fillna("").astype(str)
    df["cst"] = df["cst"].fillna("").astype(str)
    df["fornecedor_doc"] = df["fornecedor_doc"].map(normalizar_doc)
    df["fornecedor_nome"] = df["fornecedor_nome"].fillna("").astype(str)
    df["nota_numero"] = df["nota_numero"].fillna("").astype(str)
    df["grupo"] = [
        chave_produto(ncm, desc, un)
        for ncm, desc, un in zip(df["ncm_limpo"], df["xprod"], df["unidade"])
    ]
    return df


# --------------------------------------------------------------------------- #
# agregação: uma linha por produto
# --------------------------------------------------------------------------- #
def _media_ponderada(quantidades: pd.Series, precos: pd.Series) -> float:
    pesos = quantidades.fillna(0.0)
    total = float(pesos.sum())
    if total <= 0:
        return float(precos.mean()) if len(precos) else 0.0
    return float((precos.fillna(0.0) * pesos).sum() / total)


def _moda(valores: pd.Series) -> str:
    limpos = valores.fillna("").astype(str)
    limpos = limpos[limpos.str.len() > 0]
    if limpos.empty:
        return ""
    contagem = limpos.value_counts()
    return str(contagem.index[0])


def agregar_catalogo(df: pd.DataFrame, hoje: datetime | None = None) -> pd.DataFrame:
    """Uma linha por produto, com valores unitários e cobertura de fornecedores."""
    colunas = [
        "grupo", "descricao", "descricao_original", "ncm", "ncm_rotulo",
        "unidade", "cfop", "cst", "compras", "fornecedores", "quantidade_total",
        "valor_total", "valor_desconto", "preco_medio", "preco_minimo",
        "preco_maximo", "ultimo_preco", "variacao_pct", "primeira_compra",
        "ultima_compra", "dias_sem_compra",
    ]
    if df is None or df.empty:
        return pd.DataFrame(columns=colunas)

    hoje = hoje or datetime.now()
    linhas: list[dict] = []

    for grupo, bloco in df.groupby("grupo", sort=False):
        ordenado = bloco.sort_values(["data_emissao", "nota_numero"])
        ultima = ordenado.iloc[-1]
        primeira_data = str(ordenado.iloc[0]["data_emissao"] or "")
        ultima_data = str(ultima["data_emissao"] or "")

        # Preço da última compra e da compra imediatamente anterior distinta.
        precos = (
            ordenado.groupby("data_emissao")["valor_unitario"].mean()
            .sort_index()
        )
        ultimo_preco = float(ultima["valor_unitario"] or 0.0)
        variacao = float("nan")
        if len(precos) >= 2:
            anterior = float(precos.iloc[-2])
            if anterior > 0:
                variacao = round((ultimo_preco / anterior - 1.0) * 100.0, 2)

        try:
            dias = (
                hoje - datetime.strptime(ultima_data[:10], "%Y-%m-%d")).days
        except (ValueError, TypeError):
            dias = None

        linhas.append({
            "grupo": grupo,
            "descricao": str(ultima["descricao"] or ""),
            "descricao_original": str(ultima["descricao_original"] or ""),
            "ncm": str(ultima["ncm_limpo"] or ""),
            "ncm_rotulo": str(ultima["ncm_rotulo"] or NCM_NAO_INFORMADO),
            "unidade": str(ultima["unidade"] or ""),
            "cfop": _moda(bloco["cfop"]),
            "cst": _moda(bloco["cst"]),
            "compras": int(bloco["chave"].nunique()),
            "fornecedores": int(bloco["fornecedor_doc"].nunique()),
            "quantidade_total": round(float(bloco["quantidade"].sum()), 4),
            "valor_total": round(float(bloco["valor_total"].sum()), 2),
            "valor_desconto": round(float(bloco["valor_desconto"].sum()), 2),
            "preco_medio": round(
                _media_ponderada(bloco["quantidade"],
                                 bloco["valor_unitario"]), 4
            ),
            "preco_minimo": round(float(bloco["valor_unitario"].min()), 4),
            "preco_maximo": round(float(bloco["valor_unitario"].max()), 4),
            "ultimo_preco": round(ultimo_preco, 4),
            "variacao_pct": None if pd.isna(variacao) else variacao,
            "primeira_compra": primeira_data,
            "ultima_compra": ultima_data,
            "dias_sem_compra": dias,
        })

    catalogo = pd.DataFrame(linhas, columns=colunas)
    return catalogo.sort_values("valor_total", ascending=False).reset_index(drop=True)


def historico_produto(df: pd.DataFrame, grupo: str) -> pd.DataFrame:
    """Compras de um produto, uma linha por nota, com o fornecedor."""
    if df is None or df.empty or not grupo:
        return pd.DataFrame()

    bloco = df[df["grupo"] == grupo]
    if bloco.empty:
        return pd.DataFrame()

    agrupado = (
        bloco.groupby(
            ["data_emissao", "nota_numero", "fornecedor_nome", "cfop"], dropna=False
        )
        .agg(quantidade=("quantidade", "sum"),
             valor_unitario=("valor_unitario", "mean"),
             valor_total=("valor_total", "sum"),
             desconto=("valor_desconto", "sum"))
        .reset_index()
        .sort_values(["data_emissao", "nota_numero"])
    )

    agrupado["variacao_pct"] = (
        agrupado["valor_unitario"].pct_change().mul(100).round(2)
    )
    return agrupado.rename(columns={
        "data_emissao": "Data",
        "nota_numero": "Nota",
        "fornecedor_nome": "Fornecedor",
        "cfop": "CFOP",
        "quantidade": "Quantidade",
        "valor_unitario": "Valor unitário",
        "valor_total": "Valor total",
        "desconto": "Desconto",
        "variacao_pct": "Variação %",
    })


def resumo_catalogo(catalogo: pd.DataFrame) -> dict:
    """Números do rodapé da aba."""
    if catalogo is None or catalogo.empty:
        return {
            "produtos": 0, "sem_ncm": 0, "multi_fornecedor": 0,
            "valor_total": 0.0,
        }
    sem_ncm = catalogo["ncm"].fillna("").str.len() < 8
    return {
        "produtos": int(len(catalogo)),
        "sem_ncm": int(sem_ncm.sum()),
        "multi_fornecedor": int((catalogo["fornecedores"] >= 2).sum()),
        "valor_total": float(catalogo["valor_total"].sum()),
    }
