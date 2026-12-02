"""Agregações, KPIs e alertas sobre as notas importadas.

A dimensão central aqui NÃO é o campo tpNF do XML. O tpNF descreve a
operação do ponto de vista de quem emitiu — uma nota de compra chega
sempre com tpNF=1 (saída do fornecedor). O que define a análise é o PAPEL
da nota para a empresa: ela aparece como destinatária (compra), como
emitente (venda) ou em nenhuma das pontas (terceiro).
"""
from __future__ import annotations

import re

import pandas as pd

MESES = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr", 5: "Mai", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}

STATUS_EXCLUIDOS = ("Cancelada", "Denegada")

PAPEL_COMPRA = "Compra"
PAPEL_VENDA = "Venda"
PAPEL_TERCEIRO = "Terceiro"
PAPEL_INDEFINIDO = "Não definido"

PAPEIS = (PAPEL_COMPRA, PAPEL_VENDA, PAPEL_TERCEIRO, PAPEL_INDEFINIDO)


def moeda(valor: float) -> str:
    """Formata em reais no padrão brasileiro."""
    if valor is None:
        return "R$ 0,00"
    texto = f"{valor:,.2f}".replace(
        ",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def _doc(valor) -> str:
    """Só os dígitos de um CNPJ/CPF; vazio quando ausente."""
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass
    return re.sub(r"\D", "", str(valor))


class Analisador:
    def __init__(self, repositorio, cnpj_empresa: str = ""):
        self.repo = repositorio
        self.cnpj_empresa = _doc(cnpj_empresa)
        self._cache_notas: pd.DataFrame | None = None
        self._cache_itens: pd.DataFrame | None = None

    # ------------------------------------------------------------------ #
    # empresa e cache
    # ------------------------------------------------------------------ #
    def definir_empresa(self, cnpj: str) -> None:
        """Troca o CNPJ analisado. O papel é derivado, não precisa de cache novo."""
        self.cnpj_empresa = _doc(cnpj)

    def invalidar_cache(self) -> None:
        """Chame após uma sincronização para reler do banco."""
        self._cache_notas = None
        self._cache_itens = None

    def _todas_as_notas(self) -> pd.DataFrame:
        if self._cache_notas is None:
            self._cache_notas = self.repo.notas_df()
        return self._cache_notas

    def _todos_os_itens(self) -> pd.DataFrame:
        if self._cache_itens is None:
            self._cache_itens = self.repo.itens_df()
        return self._cache_itens

    # ------------------------------------------------------------------ #
    # papel da nota (a dimensão que importa)
    # ------------------------------------------------------------------ #
    def _aplicar_papel(self, df: pd.DataFrame) -> pd.DataFrame:
        """Classifica cada nota e resolve a contraparte comercial."""
        if df.empty:
            return df

        df = df.copy()
        emit = df["emit_cnpj"].fillna("").map(_doc)
        dest = df["dest_cnpj"].fillna("").map(_doc)
        empresa = self.cnpj_empresa

        if not empresa:
            papel = pd.Series(PAPEL_INDEFINIDO, index=df.index, dtype="object")
        else:
            papel = pd.Series(PAPEL_TERCEIRO, index=df.index, dtype="object")
            papel = papel.mask(dest.eq(empresa), PAPEL_COMPRA)
            papel = papel.mask(emit.eq(empresa), PAPEL_VENDA)

        df["papel"] = papel
        eh_venda = papel.eq(PAPEL_VENDA)

        df["contraparte_nome"] = df["emit_nome"].where(
            ~eh_venda, df["dest_nome"])
        df["contraparte_doc"] = emit.where(~eh_venda, dest)
        df["contraparte_uf"] = df["emit_uf"].where(~eh_venda, "")
        return df

    def notas(
        self,
        ano=None,
        mes=None,
        papel=None,
        incluir_canceladas: bool = False,
    ) -> pd.DataFrame:
        """Notas filtradas e já com as colunas 'papel' e 'contraparte_*'."""
        df = self._todas_as_notas()
        if df.empty:
            return df

        df = self._aplicar_papel(df)

        if not incluir_canceladas:
            df = df[~df["status"].isin(STATUS_EXCLUIDOS)]
        if ano not in (None, "", "Todos"):
            df = df[df["ano"] == int(ano)]
        if mes not in (None, "", "Todos"):
            df = df[df["mes"] == int(mes)]
        if papel in PAPEIS:
            df = df[df["papel"] == papel]
        return df.copy()

    def itens(self, chaves=None) -> pd.DataFrame:
        df = self._todos_os_itens()
        if chaves is not None and not df.empty:
            df = df[df["chave"].isin(list(chaves))]
        return df

    def anos(self) -> list[int]:
        return self.repo.anos_disponiveis()

    def resumo_papeis(self, df: pd.DataFrame) -> dict:
        """Quantidade de notas por papel, sempre com as quatro chaves."""
        if df.empty:
            return {p: 0 for p in PAPEIS}
        contagem = df["papel"].value_counts(
        ).to_dict() if "papel" in df.columns else {}
        return {p: int(contagem.get(p, 0)) for p in PAPEIS}

    def papel_predominante(self, df: pd.DataFrame) -> str:
        """Papel com maior quantidade de notas: define os rótulos da tela."""
        resumo = self.resumo_papeis(df)
        if not any(resumo.values()):
            return PAPEL_INDEFINIDO
        return max(resumo.items(), key=lambda par: par[1])[0]

    @staticmethod
    def rotulo_contraparte(papel: str) -> str:
        """Como chamar a outra ponta da nota."""
        return {
            PAPEL_COMPRA: "Fornecedor",
            PAPEL_VENDA: "Cliente",
            PAPEL_TERCEIRO: "Contraparte",
        }.get(papel, "Contraparte")

    @staticmethod
    def rotulo_icms(papel: str) -> str:
        """Crédito nas compras, débito nas vendas."""
        return {
            PAPEL_COMPRA: "Crédito ICMS",
            PAPEL_VENDA: "Débito ICMS",
        }.get(papel, "ICMS destacado")

    # ------------------------------------------------------------------ #
    # KPIs
    # ------------------------------------------------------------------ #
    def kpis(self, df: pd.DataFrame) -> dict:
        vazio = {
            "valor_total": 0.0, "notas": 0, "fornecedores": 0, "contrapartes": 0,
            "itens": 0, "ticket_medio": 0.0, "credito_icms": 0.0, "credito_ipi": 0.0,
            "credito_pis_cofins": 0.0, "debito_icms": 0.0, "debito_ipi": 0.0,
            "debito_pis_cofins": 0.0, "icms_destacado": 0.0, "st": 0.0, "frete": 0.0,
            "periodo": "-", "maior_fornecedor": "-", "maior_contraparte": "-",
            "qtd_compras": 0, "qtd_vendas": 0, "qtd_terceiros": 0,
            "qtd_indefinidas": 0, "papel_predominante": PAPEL_INDEFINIDO,
        }
        if df.empty:
            return vazio

        compras = df[df["papel"] == PAPEL_COMPRA]
        vendas = df[df["papel"] == PAPEL_VENDA]
        resumo = self.resumo_papeis(df)
        ranking = self.fornecedores(df)
        maior = (
            f"{ranking.iloc[0]['emit_nome']} ({ranking.iloc[0]['participacao']:.1f}%)"
            if not ranking.empty else "-"
        )

        return {
            "valor_total": float(df["valor_total"].sum()),
            "notas": int(df["chave"].nunique()),
            "fornecedores": int(df["contraparte_doc"].nunique()),
            "contrapartes": int(df["contraparte_doc"].nunique()),
            "itens": int(df["qtd_itens"].sum()),
            "ticket_medio": float(df["valor_total"].mean()),
            # crédito = imposto destacado em nota de compra (você se credita)
            "credito_icms": float(compras["valor_icms"].sum()),
            "credito_ipi": float(compras["valor_ipi"].sum()),
            "credito_pis_cofins": float(
                compras["valor_pis"].sum() + compras["valor_cofins"].sum()
            ),
            # débito = imposto destacado em nota de venda (você recolhe)
            "debito_icms": float(vendas["valor_icms"].sum()),
            "debito_ipi": float(vendas["valor_ipi"].sum()),
            "debito_pis_cofins": float(
                vendas["valor_pis"].sum() + vendas["valor_cofins"].sum()
            ),
            "icms_destacado": float(df["valor_icms"].sum()),
            "st": float(df["valor_st"].sum()),
            "frete": float(df["valor_frete"].sum()),
            "periodo": self._periodo(df),
            "maior_fornecedor": maior,
            "maior_contraparte": maior,
            "qtd_compras": resumo[PAPEL_COMPRA],
            "qtd_vendas": resumo[PAPEL_VENDA],
            "qtd_terceiros": resumo[PAPEL_TERCEIRO],
            "qtd_indefinidas": resumo[PAPEL_INDEFINIDO],
            "papel_predominante": self.papel_predominante(df),
        }

    @staticmethod
    def _periodo(df: pd.DataFrame) -> str:
        datas = df["data_emissao"].dropna()
        datas = datas[datas.astype(str).str.len() >= 10]
        if datas.empty:
            return "-"
        return f"{datas.min()} a {datas.max()}"

    # ------------------------------------------------------------------ #
    # séries
    # ------------------------------------------------------------------ #
    def mensal(self, df: pd.DataFrame) -> pd.DataFrame:
        colunas = ["ano", "mes", "rotulo", "notas", "valor", "ticket_medio",
                   "icms", "ipi", "st", "frete", "desconto", "acumulado", "variacao"]
        if df.empty:
            return pd.DataFrame(columns=colunas)

        agrupado = (
            df.groupby(["ano", "mes"])
              .agg(notas=("chave", "nunique"),
                   valor=("valor_total", "sum"),
                   icms=("valor_icms", "sum"),
                   ipi=("valor_ipi", "sum"),
                   st=("valor_st", "sum"),
                   frete=("valor_frete", "sum"),
                   desconto=("valor_desconto", "sum"))
              .reset_index()
              .sort_values(["ano", "mes"])
        )
        agrupado["rotulo"] = agrupado.apply(
            lambda r: f"{MESES.get(int(r['mes']), '?')}/{int(r['ano'])}", axis=1
        )
        agrupado["ticket_medio"] = (
            agrupado["valor"] / agrupado["notas"].replace(0, pd.NA)
        ).fillna(0.0)
        agrupado["acumulado"] = agrupado["valor"].cumsum()
        agrupado["variacao"] = agrupado["valor"].pct_change().mul(100).round(2)
        return agrupado[colunas]

    def fornecedores(self, df: pd.DataFrame) -> pd.DataFrame:
        """Ranking da contraparte comercial (fornecedor ou cliente, conforme o papel).

        Mantém os nomes de coluna emit_* por compatibilidade com reports.py.
        """
        colunas = ["emit_cnpj", "emit_nome", "emit_uf", "notas", "valor",
                   "ticket_medio", "icms", "ipi", "st", "participacao",
                   "acumulado", "classe", "ultima"]
        if df.empty:
            return pd.DataFrame(columns=colunas)

        agrupado = (
            df.groupby(["contraparte_doc", "contraparte_nome", "contraparte_uf"],
                       dropna=False)
            .agg(notas=("chave", "nunique"),
                 valor=("valor_total", "sum"),
                 ticket_medio=("valor_total", "mean"),
                 icms=("valor_icms", "sum"),
                 ipi=("valor_ipi", "sum"),
                 st=("valor_st", "sum"),
                 ultima=("data_emissao", "max"))
            .reset_index()
            .rename(columns={
                "contraparte_doc": "emit_cnpj",
                "contraparte_nome": "emit_nome",
                "contraparte_uf": "emit_uf",
            })
            .sort_values("valor", ascending=False)
        )
        total = agrupado["valor"].sum()
        agrupado["participacao"] = (
            (agrupado["valor"] / total * 100).round(2) if total else 0.0
        )
        agrupado["acumulado"] = agrupado["participacao"].cumsum().round(2)
        agrupado["classe"] = agrupado["acumulado"].apply(
            lambda p: "A" if p <= 80 else ("B" if p <= 95 else "C")
        )
        return agrupado[colunas].reset_index(drop=True)

    def serie_fornecedor_mes(self, df: pd.DataFrame, top: int = 5) -> pd.DataFrame:
        """Pivot mês x contraparte (top N por valor) para gráfico empilhado."""
        if df.empty:
            return pd.DataFrame()
        ordem = self.mensal(df)["rotulo"].tolist()
        selecionados = self.fornecedores(df).head(top)

        sub = df.copy()
        sub["rotulo"] = sub.apply(
            lambda r: f"{MESES.get(int(r['mes']), '?')}/{int(r['ano'])}", axis=1
        )
        mapa = {
            linha["emit_cnpj"]: str(linha["emit_nome"])[:18]
            for _, linha in selecionados.iterrows()
        }
        sub["contraparte"] = sub["contraparte_doc"].map(mapa)
        sub = sub[sub["contraparte"].notna()]

        pivot = sub.pivot_table(
            index="rotulo", columns="contraparte", values="valor_total",
            aggfunc="sum", fill_value=0.0,
        )
        return pivot.reindex([r for r in ordem if r in pivot.index])

    def top_produtos(self, df_itens: pd.DataFrame, n: int = 20) -> pd.DataFrame:
        colunas = ["cprod", "xprod", "ncm", "unidade",
                   "quantidade", "valor", "preco_medio"]
        if df_itens.empty:
            return pd.DataFrame(columns=colunas)
        agrupado = (
            df_itens.groupby(
                ["cprod", "xprod", "ncm", "unidade"], dropna=False)
            .agg(quantidade=("quantidade", "sum"), valor=("valor_total", "sum"))
            .reset_index()
            .sort_values("valor", ascending=False)
            .head(n)
        )
        agrupado["preco_medio"] = agrupado.apply(
            lambda r: r["valor"] / r["quantidade"] if r["quantidade"] else 0.0, axis=1
        )
        return agrupado[colunas].reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # qualidade e alertas
    # ------------------------------------------------------------------ #
    def alertas(self, df: pd.DataFrame) -> list[dict]:
        alertas: list[dict] = []
        if df.empty:
            return [{
                "tipo": "Base vazia",
                "descricao": "Nenhuma nota importada para os filtros atuais.",
                "qtd": 0,
            }]

        if not self.cnpj_empresa:
            alertas.append({
                "tipo": "CNPJ da empresa não configurado",
                "descricao": "Sem o CNPJ não é possível separar compras de vendas. "
                             "Cadastre a empresa na barra superior.",
                "qtd": int(len(df)),
            })

        resumo = self.resumo_papeis(df)
        if resumo[PAPEL_TERCEIRO]:
            alertas.append({
                "tipo": "Notas de terceiros",
                "descricao": "Arquivos na pasta em que o CNPJ analisado não aparece "
                             "como emitente nem destinatário.",
                "qtd": resumo[PAPEL_TERCEIRO],
            })

        canceladas = int((df["status"] != "Autorizada").sum())
        if canceladas:
            alertas.append({
                "tipo": "Documento sem autorização válida",
                "descricao": "Notas canceladas, denegadas ou sem protocolo "
                             "foram desconsideradas nos totais.",
                "qtd": canceladas,
            })

        sem_valor = int((df["valor_total"] <= 0).sum())
        if sem_valor:
            alertas.append({
                "tipo": "Valor zerado",
                "descricao": "Notas com valor total igual a zero — "
                             "verifique devolução ou bonificação.",
                "qtd": sem_valor,
            })

        itens = self.itens(df["chave"])
        if not itens.empty:
            qtd_sem_ncm = int((itens["ncm"].fillna(
                "").astype(str).str.len() < 8).sum())
            if qtd_sem_ncm:
                alertas.append({
                    "tipo": "NCM incompleto",
                    "descricao": "Itens sem NCM de oito dígitos — risco em "
                                 "escrituração e classificação fiscal.",
                    "qtd": qtd_sem_ncm,
                })

            sem_cst = int((itens["cst"].fillna(
                "").astype(str).str.len() == 0).sum())
            if sem_cst:
                alertas.append({
                    "tipo": "CST/CSOSN ausente",
                    "descricao": "Itens sem CST ou CSOSN — impede confirmar o "
                                 "aproveitamento do imposto no item.",
                    "qtd": sem_cst,
                })

        duplicadas = df.groupby(
            ["contraparte_doc", "numero", "valor_total"]
        ).size()
        duplicadas = duplicadas[duplicadas > 1]
        if not duplicadas.empty:
            alertas.append({
                "tipo": "Possível duplicidade",
                "descricao": "Mesma contraparte, número e valor em mais de uma nota.",
                "qtd": int(duplicadas.sum() - len(duplicadas)),
            })

        if len(df) >= 8:
            q1, q3 = df["valor_total"].quantile([0.25, 0.75])
            limite = q3 + 1.5 * (q3 - q1)
            fora = int((df["valor_total"] > limite).sum())
            if fora:
                alertas.append({
                    "tipo": "Valor atípico",
                    "descricao": f"Notas acima de {moeda(limite)} (critério IQR) — "
                    "revisar aderência ao pedido.",
                    "qtd": fora,
                })

        return alertas
