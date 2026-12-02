"""Cache local (SQLite) com sincronização incremental dos XMLs.

Para migrar para SQL Server, basta reescrever esta classe:
o restante da aplicação consome apenas `notas_df()` e `itens_df()`.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from .parser import parse_arquivo

SCHEMA = """
CREATE TABLE IF NOT EXISTS notas (
    chave             TEXT PRIMARY KEY,
    arquivo           TEXT,
    numero            TEXT,
    serie             TEXT,
    modelo            TEXT,
    data_emissao      TEXT,
    ano               INTEGER,
    mes               INTEGER,
    tipo_operacao     INTEGER,
    natureza          TEXT,
    emit_cnpj         TEXT,
    emit_nome         TEXT,
    emit_uf           TEXT,
    emit_crt          TEXT,
    dest_cnpj         TEXT,
    dest_nome         TEXT,
    valor_produtos    REAL,
    valor_frete       REAL,
    valor_seguro      REAL,
    valor_desconto    REAL,
    valor_outros      REAL,
    valor_total       REAL,
    valor_icms        REAL,
    valor_ipi         REAL,
    valor_pis         REAL,
    valor_cofins      REAL,
    valor_st          REAL,
    valor_icms_st     REAL,
    valor_aprox_trib  REAL,
    cfop              TEXT,
    qtd_itens         INTEGER,
    status            TEXT,
    duplicatas        TEXT,
    importado_em      TEXT
);

CREATE TABLE IF NOT EXISTS itens (
    chave           TEXT,
    n_item          INTEGER,
    cprod           TEXT,
    xprod           TEXT,
    ncm             TEXT,
    cfop            TEXT,
    unidade         TEXT,
    quantidade      REAL,
    valor_unitario  REAL,
    valor_total     REAL,
    valor_desconto  REAL,
    cst             TEXT,
    PRIMARY KEY (chave, n_item)
);

CREATE TABLE IF NOT EXISTS arquivos (
    caminho       TEXT PRIMARY KEY,
    hash          TEXT,
    chave         TEXT,
    importado_em  TEXT
);

CREATE INDEX IF NOT EXISTS ix_notas_ano_mes    ON notas (ano, mes);
CREATE INDEX IF NOT EXISTS ix_notas_emitente   ON notas (emit_cnpj);
CREATE INDEX IF NOT EXISTS ix_itens_produto    ON itens (cprod);
"""

CAMPOS_NOTAS = [
    "chave", "arquivo", "numero", "serie", "modelo", "data_emissao", "ano", "mes",
    "tipo_operacao", "natureza", "emit_cnpj", "emit_nome", "emit_uf", "emit_crt",
    "dest_cnpj", "dest_nome", "valor_produtos", "valor_frete", "valor_seguro",
    "valor_desconto", "valor_outros", "valor_total", "valor_icms", "valor_ipi",
    "valor_pis", "valor_cofins", "valor_st", "valor_icms_st", "valor_aprox_trib",
    "cfop", "qtd_itens", "status", "duplicatas", "importado_em",
]


class Repositorio:
    def __init__(self, caminho_banco: Path):
        self.caminho = Path(caminho_banco)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as conn, conn:
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ #
    # infraestrutura
    # ------------------------------------------------------------------ #
    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.caminho, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @staticmethod
    def _hash(arquivo: Path) -> str:
        h = hashlib.sha1()
        with open(arquivo, "rb") as f:
            for bloco in iter(lambda: f.read(65536), b""):
                h.update(bloco)
        return h.hexdigest()

    # ------------------------------------------------------------------ #
    # sincronização
    # ------------------------------------------------------------------ #
    def sync(self, pasta, callback=None) -> dict:
        """Varre a pasta e importa somente XMLs novos ou modificados."""
        pasta = Path(pasta)
        resumo = {
            "arquivos": 0,
            "novos": 0,
            "atualizados": 0,
            "sem_alteracao": 0,
            "eventos": 0,
            "ignorados": 0,
            "erros": [],
            "inicio": datetime.now(),
        }
        arquivos = sorted(
            p for p in pasta.rglob("*") if p.is_file() and p.suffix.lower() == ".xml"
        )
        resumo["arquivos"] = len(arquivos)
        if not arquivos:
            resumo["fim"] = datetime.now()
            return resumo

        pendentes = 0
        with closing(self._conectar()) as conn, conn:
            for indice, arq in enumerate(arquivos, start=1):
                if callback:
                    callback(indice, len(arquivos), arq.name)
                try:
                    hash_novo = self._hash(arq)
                except OSError as exc:
                    resumo["erros"].append(f"{arq.name}: {exc}")
                    continue

                anterior = conn.execute(
                    "SELECT hash FROM arquivos WHERE caminho = ?", (str(arq),)
                ).fetchone()
                if anterior and anterior["hash"] == hash_novo:
                    resumo["sem_alteracao"] += 1
                    continue

                resultado = parse_arquivo(arq, hash_novo)
                tipo = resultado.get("tipo")

                if tipo == "nota":
                    self._gravar_nota(conn, resultado, hash_novo)
                    if anterior:
                        resumo["atualizados"] += 1
                    else:
                        resumo["novos"] += 1
                elif tipo == "evento":
                    self._aplicar_evento(conn, resultado)
                    resumo["eventos"] += 1
                else:
                    resumo["ignorados"] += 1
                    resumo["erros"].append(
                        f"{arq.name}: {resultado.get('mensagem', '')}")

                self._registrar_arquivo(conn, str(arq), hash_novo, resultado)
                pendentes += 1
                if pendentes >= 300:
                    conn.commit()
                    pendentes = 0

        resumo["fim"] = datetime.now()
        return resumo

    def _gravar_nota(self, conn: sqlite3.Connection, resultado: dict, hash_novo: str) -> None:
        dados = dict(resultado["dados"])
        dados["duplicatas"] = json.dumps(
            resultado.get("duplicatas", []), ensure_ascii=False)
        dados["importado_em"] = datetime.now().isoformat(timespec="seconds")

        colunas = ", ".join(CAMPOS_NOTAS)
        marcadores = ", ".join("?" for _ in CAMPOS_NOTAS)
        valores = [dados.get(c) for c in CAMPOS_NOTAS]

        conn.execute(
            f"INSERT INTO notas ({colunas}) VALUES ({marcadores}) "
            f"ON CONFLICT(chave) DO UPDATE SET "
            + ", ".join(f"{c} = excluded.{c}" for c in CAMPOS_NOTAS if c != "chave"),
            valores,
        )

        conn.execute("DELETE FROM itens WHERE chave = ?", (dados["chave"],))
        for item in resultado.get("itens", []):
            conn.execute(
                "INSERT INTO itens (chave, n_item, cprod, xprod, ncm, cfop, unidade, "
                "quantidade, valor_unitario, valor_total, valor_desconto, cst) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    dados["chave"], item["n_item"], item["cprod"], item["xprod"], item["ncm"],
                    item["cfop"], item["unidade"], item["quantidade"], item["valor_unitario"],
                    item["valor_total"], item["valor_desconto"], item["cst"],
                ),
            )

    def _aplicar_evento(self, conn: sqlite3.Connection, resultado: dict) -> None:
        for chave in resultado.get("cancelamentos", []):
            conn.execute(
                "UPDATE notas SET status = 'Cancelada' WHERE chave = ?", (chave,))

    def _registrar_arquivo(self, conn, caminho: str, hash_novo: str, resultado: dict) -> None:
        chave = resultado.get("dados", {}).get("chave", "")
        conn.execute(
            "INSERT INTO arquivos (caminho, hash, chave, importado_em) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(caminho) DO UPDATE SET hash = excluded.hash, "
            "chave = excluded.chave, importado_em = excluded.importado_em",
            (caminho, hash_novo, chave, datetime.now().isoformat(timespec="seconds")),
        )

    # ------------------------------------------------------------------ #
    # leitura
    # ------------------------------------------------------------------ #
    def notas_df(self) -> pd.DataFrame:
        with closing(self._conectar()) as conn:
            return pd.read_sql_query("SELECT * FROM notas", conn)

    def itens_df(self) -> pd.DataFrame:
        with closing(self._conectar()) as conn:
            return pd.read_sql_query("SELECT * FROM itens", conn)

    def anos_disponiveis(self) -> list[int]:
        with closing(self._conectar()) as conn:
            linhas = conn.execute(
                "SELECT DISTINCT ano FROM notas WHERE ano > 0 ORDER BY ano"
            ).fetchall()
        return [linha["ano"] for linha in linhas]
