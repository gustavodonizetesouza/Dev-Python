"""Utilitário standalone para corrigir conexões sem abrir o app.

Uso:
    python fix_conexao.py
    python fix_conexao.py --id 1
    python fix_conexao.py --id 1 --usuario sa --senha 'NovaSenha#2026' --testar
    python fix_conexao.py --id 1 --banco GerenciadorTestePoly --testar

Lê/grava apenas no SQLite de configuração (data/gerenciador_config.db).
Não importa PySide6 nem MainWindow — resolve o caso em que o app não abre.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DB = BASE_DIR / "data" / "gerenciador_config.db"

_JA_GRAVADO = object()


def log(msg=""):
    print(msg)


def abrir():
    if not CONFIG_DB.exists():
        log(f"[ERRO] Config não encontrado: {CONFIG_DB}")
        log("Informe o caminho com --config.")
        sys.exit(2)
    conn = sqlite3.connect(CONFIG_DB)
    conn.row_factory = sqlite3.Row
    return conn


def colunas(conn):
    return [r[1] for r in conn.execute("PRAGMA table_info(conexoes)")]


def valor_senha(senha, conexao_id):
    """Grava a senha usando o helper do projeto, se existir.

    Ordem: salvar_senha(id, senha) -> criptografar(senha) -> texto puro.
    """
    try:
        from utils.seguranca import salvar_senha  # type: ignore
        try:
            salvar_senha(conexao_id, senha)
            return _JA_GRAVADO
        except Exception:
            pass
    except Exception:
        pass

    try:
        from utils import seguranca  # type: ignore
        for nome in ("criptografar_senha", "criptografar", "hash_senha"):
            fn = getattr(seguranca, nome, None)
            if callable(fn):
                try:
                    return fn(senha)
                except Exception:
                    continue
    except Exception:
        pass

    return senha


def listar(conn):
    cols = colunas(conn)
    campos = [c for c in ("id", "nome", "tipo", "host", "porta",
                          "banco", "usuario", "driver", "cliente_id")
              if c in cols]
    linhas = conn.execute(
        f"SELECT {', '.join(campos)} FROM conexoes ORDER BY id").fetchall()
    if not linhas:
        log("Nenhuma conexão cadastrada.")
        return

    largura = {}
    for c in campos:
        largura[c] = max([len(c)] + [len(str(r[c] or "")) for r in linhas])
    cab = "  ".join(c.ljust(largura[c]) for c in campos)
    log(cab)
    log("-" * len(cab))
    for r in linhas:
        log("  ".join(str(r[c] or "").ljust(largura[c]) for c in campos))


def detalhar(conn, conexao_id):
    cols = colunas(conn)
    r = conn.execute("SELECT * FROM conexoes WHERE id=?",
                     (conexao_id,)).fetchone()
    if not r:
        log(f"[ERRO] Conexão {conexao_id} não existe.")
        return
    log(f"Conexão {conexao_id}:")
    for c in cols:
        v = r[c]
        if c == "senha":
            v = "(preenchida)" if v else "(vazia)"
        log(f"  {c}: {v}")


def atualizar(conn, conexao_id, args):
    cols = colunas(conn)
    sets, params = [], []

    mapa = {
        "usuario": args.usuario,
        "host": args.host,
        "porta": args.porta,
        "banco": args.banco,
        "driver": args.driver,
        "nome": args.nome,
    }
    for campo, valor in mapa.items():
        if valor is None or campo not in cols:
            continue
        sets.append(f"{campo}=?")
        params.append(valor)

    senha_info = ""
    if args.senha is not None and "senha" in cols:
        valor = valor_senha(args.senha, conexao_id)
        if valor is _JA_GRAVADO:
            senha_info = "senha gravada pelo helper de segurança do projeto"
        else:
            sets.append("senha=?")
            params.append(valor)
            senha_info = "senha gravada na coluna 'senha'"

    if not sets and not senha_info:
        log("Nada a alterar. Use --usuario, --senha, --banco, --host, "
            "--porta ou --driver.")
        return False

    if sets:
        params.append(conexao_id)
        conn.execute(f"UPDATE conexoes SET {', '.join(sets)} WHERE id=?", params)
        conn.commit()

    log(f"Conexão {conexao_id} atualizada.")
    if senha_info:
        log(f"  -> {senha_info}")
    return True


def testar(conn, conexao_id, senha_cli=None):
    r = conn.execute("SELECT * FROM conexoes WHERE id=?",
                     (conexao_id,)).fetchone()
    if not r:
        log(f"[ERRO] Conexão {conexao_id} não existe.")
        return
    cfg = dict(r)
    tipo = (cfg.get("tipo") or "").lower()

    if tipo == "sqlite":
        caminho = Path(cfg.get("banco") or "")
        if not caminho.is_absolute():
            caminho = BASE_DIR / "data" / caminho
        if caminho.exists():
            log(f"[OK] SQLite acessível: {caminho}")
        else:
            log(f"[FALHA] Arquivo SQLite não existe: {caminho}")
        return

    try:
        import pyodbc  # noqa: F401
    except ImportError:
        log("[AVISO] pyodbc não instalado — teste pulado.")
        return

    senha = senha_cli
    if senha is None:
        try:
            from utils.seguranca import obter_senha  # type: ignore
            senha = obter_senha(cfg["id"], cfg.get("senha"))
        except Exception:
            senha = cfg.get("senha")

    driver = cfg.get("driver") or "ODBC Driver 17 for SQL Server"
    porta = cfg.get("porta") or 1433
    conn_str = (
        f"DRIVER={{{driver}}};SERVER={cfg['host']},{porta};"
        f"DATABASE={cfg['banco']};UID={cfg['usuario']};PWD={senha};"
        f"TrustServerCertificate=yes"
    )
    try:
        import pyodbc
        c = pyodbc.connect(conn_str, timeout=8)
        cur = c.cursor()
        cur.execute("SELECT DB_NAME(), SUSER_NAME()")
        banco, usuario = cur.fetchone()
        c.close()
        log(f"[OK] Conectado. Banco: {banco} | Login: {usuario}")
    except Exception as e:
        log(f"[FALHA] {e}")


def main():
    global CONFIG_DB

    ap = argparse.ArgumentParser(
        description="Corrige conexões sem abrir o app.")
    ap.add_argument("--config", help="Caminho alternativo do gerenciador_config.db")
    ap.add_argument("--id", type=int, dest="conexao_id")
    ap.add_argument("--usuario")
    ap.add_argument("--senha")
    ap.add_argument("--banco")
    ap.add_argument("--host")
    ap.add_argument("--porta")
    ap.add_argument("--driver")
    ap.add_argument("--nome")
    ap.add_argument("--testar", action="store_true")
    args = ap.parse_args()

    if args.config:
        CONFIG_DB = Path(args.config)

    conn = abrir()

    if args.conexao_id is None:
        listar(conn)
        log("")
        log("Alterar: python fix_conexao.py --id 1 --usuario sa "
            "--senha 'SuaSenha' --testar")
        conn.close()
        return

    detalhar(conn, args.conexao_id)

    if any([args.usuario, args.senha, args.banco, args.host,
            args.porta, args.driver, args.nome]):
        log("")
        atualizar(conn, args.conexao_id, args)
        log("")
        detalhar(conn, args.conexao_id)

    if args.testar:
        log("")
        log("Testando conexão...")
        testar(conn, args.conexao_id, args.senha)

    conn.close()


if __name__ == "__main__":
    main()