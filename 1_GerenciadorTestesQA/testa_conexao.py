"""Testa variantes de conexão SQL Server para isolar porta/instância.

Uso: py testa_conexao.py --id 5
"""
import argparse
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent
CFG = BASE / "data" / "gerenciador_config.db"


def carregar_senha(cfg):
    try:
        from utils.seguranca import obter_senha
        return obter_senha(cfg["id"], cfg.get("senha"))
    except Exception:
        return cfg.get("senha") or ""


def tentar(nome, conn_str, timeout=6):
    try:
        import pyodbc
    except ImportError:
        print("[AVISO] pyodbc não instalado neste interpretador.")
        return False
    try:
        c = pyodbc.connect(conn_str, timeout=timeout)
        cur = c.cursor()
        cur.execute("SELECT @@SERVERNAME, DB_NAME(), SUSER_NAME()")
        srv, banco, login = cur.fetchone()
        c.close()
        print(f"[OK]   {nome}")
        print(f"       servidor={srv} banco={banco} login={login}")
        print(f"       >>> {conn_str}")
        return True
    except Exception as e:
        primeira = str(e).split(";")[0][:120]
        print(f"[FALHA] {nome}: {primeira}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, default=5)
    ap.add_argument("--senha")
    args = ap.parse_args()

    c = sqlite3.connect(CFG)
    c.row_factory = sqlite3.Row
    r = c.execute("SELECT * FROM conexoes WHERE id=?", (args.id,)).fetchone()
    if not r:
        print(f"Conexão {args.id} não existe.")
        return
    cfg = dict(r)
    senha = args.senha or carregar_senha(cfg)
    driver = cfg.get("driver") or "ODBC Driver 18 for SQL Server"
    host = (cfg.get("host") or "").strip()
    banco = cfg.get("banco")
    usuario = cfg.get("usuario")

    print(f"Conexão {args.id} — {cfg.get('nome')}")
    print(f"host={host} usuario={usuario} banco={banco}")
    print(f"senha={'preenchida' if senha else 'VAZIA'}")
    print()

    def cs(servidor):
        return (f"DRIVER={{{driver}}};SERVER={servidor};DATABASE={banco};"
                f"UID={usuario};PWD={senha};TrustServerCertificate=yes")

    variantes = [
        ("instância nomeada (sem porta)", host),
        ("instância + 1433 (atual)", f"{host},1433"),
    ]
    if "\\" in host:
        maquina = host.split("\\")[0]
        instancia = host.split("\\")[1]
        variantes += [
            ("tcp: explícito", f"tcp:{host}"),
            ("local .\\instância", f".\\{instancia}"),
            ("localhost\\instância", f"localhost\\{instancia}"),
            ("nome da máquina + 1433", f"{maquina},1433"),
        ]

    achou = False
    for nome, servidor in variantes:
        if tentar(nome, cs(servidor)):
            achou = True

    print()
    if achou:
        print("Use a variante marcada [OK] como referência.")
        print("Se a vencedora for 'sem porta', o fix é remover a porta do cadastro.")
    else:
        print("Nenhuma variante conectou. Verifique:")
        print("  1. Serviço SQLBrowser rodando (instância nomeada exige).")
        print("  2. TCP/IP habilitado na instância (SQL Server Configuration Manager).")
        print("  3. Firewall liberando a porta dinâmica da instância.")
        print("  4. SQL Server Authentication habilitado (modo misto).")


if __name__ == "__main__":
    main()
