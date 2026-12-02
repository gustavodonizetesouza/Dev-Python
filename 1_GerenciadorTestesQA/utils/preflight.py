"""Verificação de prontidão do ambiente (preflight) — sem PySide6.

Transforma falha de banco em mensagem acionável em ~5 segundos, no lugar do
traceback cru do ODBC. Roda também no terminal, sem abrir o app:

    py -m utils.preflight
    py -m utils.preflight --id 5
    py -m utils.preflight --id 5 --sem-login

O que verifica:
  1. integridade do data/gerenciador_config.db (quantas conexões existem);
  2. qual conexão será usada (sessão -> padrão do cliente -> memória);
  3. driver ODBC instalado;
  4. alcançabilidade TCP (com a regra correta de instância nomeada);
  5. autenticação + banco aberto;
  6. papéis de permissão (db_owner / db_datareader / db_datawriter / db_ddladmin).

Regra de ouro embutida em montar_servidor(): host com barra invertida é
instância nomeada e NÃO recebe ",porta" — a porta é dinâmica e resolvida pelo
SQL Browser (UDP 1434). Forçar ",1433" numa instância nomeada produz
08001/258 "Login timeout expired". Foi exatamente esse o erro do episódio de
restore.
"""
from __future__ import annotations

import argparse
import socket
import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_DADOS = BASE_DIR / "data"
CONFIG_DB = PASTA_DADOS / "gerenciador_config.db"

TIMEOUT_REDE = 2.5
TIMEOUT_LOGIN = 5


# ---------------------------------------------------------------- diagnóstico
_DIAGNOSTICOS = (
    ("18456", "Credencial recusada pelo SQL Server (login ou senha)",
     "Confirme usuário e senha. Se o login foi renomeado, o usuário do banco "
     "pode ter ficado órfão:\n"
     "  USE <banco>;\n  EXEC sp_change_users_login 'Report';\n"
     "  ALTER USER <usuario> WITH LOGIN = <usuario>;"),
    ("229", "O login entrou, mas não tem permissão no objeto",
     "Conceda o papel no banco:\n"
     "  USE <banco>;\n  ALTER ROLE db_owner ADD MEMBER <usuario>;\n"
     "db_datareader sozinho não basta: o app roda ALTER TABLE nas migrações."),
    ("4060", "O banco não existe nesta instância ou o login não tem acesso",
     "Liste os bancos com: SELECT name FROM sys.databases;\n"
     "Se o nome estiver certo, crie o mapeamento:\n"
     "  USE <banco>;\n  CREATE USER <usuario> FOR LOGIN <usuario>;"),
    ("08001", "Rede/instância: a conexão TCP não chegou ao servidor",
     "1. TCP/IP habilitado na instância? (SQL Server Configuration Manager)\n"
     "2. A porta do cadastro é a porta real?\n"
     "3. Se o host tem barra invertida (instância nomeada), não informe porta "
     "fixa — deixe o SQL Browser resolver."),
    ("258", "Tempo limite de rede (nada escutando no endereço informado)",
     "Mesma investigação do 08001: TCP/IP, porta e nome de instância."),
    ("error locating server/instance", "Instância inexistente com esse nome",
     "Leia as instâncias reais no registro:\n"
     "  (Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Microsoft SQL Server"
     "\\Instance Names\\SQL').PSObject.Properties\n"
     "Instalação default chama-se MSSQLSERVER e conecta pelo host puro."),
    ("im002", "Driver ODBC não instalado",
     "Instale o 'ODBC Driver 18 for SQL Server' ou ajuste o campo driver "
     "da conexão para um driver presente na máquina."),
    ("certificado", "Certificado do SQL Server não é confiável",
     "A conexão precisa de TrustServerCertificate=yes (o app já envia) ou de "
     "um certificado válido na instância."),
    ("ssl", "Falha de SSL/TLS na conexão",
     "O Driver 18 exige Encrypt: use TrustServerCertificate=yes ou "
     "Encrypt=no no cadastro, conforme a política do servidor."),
    ("login timeout expired", "Tempo esgotado antes de autenticar",
     "O problema é de rede/instância, não de senha: o servidor não respondeu."),
    ("no module named 'pyodbc'", "pyodbc não está no interpretador em uso",
     "Rode com o mesmo Python do app: .\\.venv\\Scripts\\python.exe -m utils.preflight"),
)


def diagnosticar(erro):
    """Traduz uma exceção de banco em (causa, o_que_fazer)."""
    texto = str(erro).lower()
    for chave, causa, acao in _DIAGNOSTICOS:
        if chave in texto:
            return causa, acao
    return ("Falha não catalogada na conexão",
            "Veja o texto completo do erro e o erros.log na raiz do projeto.")


# ------------------------------------------------------------------ relatório
class Item:
    __slots__ = ("nivel", "titulo", "detalhe", "acao")

    def __init__(self, nivel, titulo, detalhe="", acao=""):
        self.nivel = nivel
        self.titulo = titulo
        self.detalhe = detalhe
        self.acao = acao

    def __str__(self):
        marca = {"ok": "[OK]   ", "aviso": "[AVISO]",
                 "erro": "[ERRO] "}[self.nivel]
        linha = f"{marca} {self.titulo}"
        if self.detalhe:
            linha += f" — {self.detalhe}"
        return linha


class Relatorio:
    """Resultado da pré-verificação."""

    def __init__(self, conexao=None):
        self.conexao = conexao or {}
        self.itens = []
        self.inicio = time.perf_counter()

    def add(self, nivel, titulo, detalhe="", acao=""):
        self.itens.append(Item(nivel, titulo, detalhe, acao))
        return self.itens[-1]

    @property
    def duracao_ms(self):
        return int((time.perf_counter() - self.inicio) * 1000)

    @property
    def ok(self):
        return not any(i.nivel == "erro" for i in self.itens)

    def resumo(self):
        erros = [i for i in self.itens if i.nivel == "erro"]
        avisos = [i for i in self.itens if i.nivel == "aviso"]
        if erros:
            return f"Conexão indisponível: {erros[0].titulo}."
        if avisos:
            return f"Conexão utilizável, com ressalva: {avisos[0].titulo}."
        return "Conexão pronta para uso."

    def texto(self):
        linhas = []
        quando = time.strftime("%d/%m/%Y %H:%M:%S")
        linhas.append(f"PRÉ-VERIFICAÇÃO — {quando}")
        cfg = self.conexao or {}
        if cfg:
            destino = cfg.get("banco") or ""
            if cfg.get("tipo") == "sqlserver" and cfg.get("host"):
                destino = f"{cfg['host']} · {destino}"
            linhas.append(
                f"Conexão: {cfg.get('nome')} ({cfg.get('tipo')}) · "
                f"usuário={cfg.get('usuario') or '-'} · {destino}"
            )
        else:
            linhas.append(
                "Conexão: banco temporário da sessão (sem persistência)")
        linhas.append("")
        for item in self.itens:
            linhas.append(str(item))
            if item.acao and item.nivel != "ok":
                for linha in item.acao.splitlines():
                    linhas.append(f"          {linha}")
        linhas.append("")
        estado = "PRONTO" if self.ok else "BLOQUEADO"
        linhas.append(
            f"Resultado: {estado} ({len(self.itens)} verificações, "
            f"{self.duracao_ms} ms)"
        )
        return "\n".join(linhas)


# ------------------------------------------------------------- infraestrutura
def montar_servidor(host, porta=None):
    """Monta o SERVER da connection string conforme o tipo de host.

    - Host vazio -> "" (inválido)
    - Host com '\\' (instância nomeada) -> devolve o host puro.
      A porta da instância é dinâmica e resolvida pelo SQL Browser; anexar
      ",1433" aqui é o que gera 08001/258 "Login timeout expired".
    - Host já com ',porta' -> devolve como está.
    - Host puro -> host,porta (padrão 1433).
    """
    host = str(host or "").strip()
    if not host:
        return ""
    if "\\" in host or "," in host:
        return host
    try:
        numero = int(porta or 1433)
    except (TypeError, ValueError):
        numero = 1433
    return f"{host},{numero}"


def _ler_conexao_config(conexao_id):
    """Lê uma conexão direto do config.db (usado no modo terminal)."""
    if not CONFIG_DB.exists():
        return None
    conn = sqlite3.connect(CONFIG_DB)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM conexoes WHERE id=?", (conexao_id,)
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def _conexao_efetiva(conexao_id=None):
    """Retorna (cfg, em_memoria) da conexão que o app realmente usaria."""
    if conexao_id is not None:
        return _ler_conexao_config(conexao_id), False
    try:
        from database.connection import Database, SESSAO_MEMORIA
    except Exception:
        return None, True
    try:
        cfg = Database._get_conexao_sessao()
        if cfg:
            return dict(cfg), False
        if Database.conexao_sessao_ativa() == SESSAO_MEMORIA:
            return None, True
        cliente = Database._get_cliente_ativo() or {}
        if cliente.get("id"):
            cfg = Database._get_conexao_padrao_cliente(cliente["id"])
            if cfg:
                return dict(cfg), False
    except Exception:
        return None, True
    return None, True


def _senha_da_conexao(cfg):
    try:
        from utils.seguranca import obter_senha
        return obter_senha(cfg.get("id"), cfg.get("senha"))
    except Exception:
        return cfg.get("senha") or ""


def _drivers_odbc():
    try:
        import pyodbc
        return list(pyodbc.drivers())
    except Exception:
        return []


def _alvo_tcp(host):
    """Extrai (maquina, porta_ou_None) para o teste de socket."""
    host = str(host or "").strip()
    if "," in host and "\\" not in host:
        maquina, _, porta = host.partition(",")
        try:
            return maquina.strip(), int(porta)
        except ValueError:
            return maquina.strip(), None
    if "\\" in host:
        return host.split("\\")[0].strip(), None
    return host, None


# ------------------------------------------------------------------ verificações
def _verificar_config(rel):
    if not CONFIG_DB.exists():
        rel.add("erro", "Arquivo de configuração não encontrado",
                str(CONFIG_DB),
                "Cadastre um cliente e uma conexão, ou restaure "
                "data/gerenciador_config.db a partir de data/backups.")
        return False
    try:
        conn = sqlite3.connect(CONFIG_DB)
        try:
            total = conn.execute("SELECT COUNT(*) FROM conexoes").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        rel.add("erro", "Configuração ilegível", str(e),
                "O arquivo pode estar corrompido. Use o backup mais recente "
                "de data/backups.")
        return False
    rel.add("ok", "Configuração local íntegra",
            f"{total} conexão(ões) cadastrada(s)")
    return True


def _verificar_sqlite(rel, cfg):
    caminho = Path(cfg.get("banco") or "")
    if not caminho.is_absolute():
        caminho = BASE_DIR / caminho
    if caminho.suffix == "":
        caminho = caminho.with_suffix(".db")
    if not caminho.exists():
        rel.add("erro", "Banco SQLite inexistente", str(caminho),
                "Ajuste o caminho no cadastro (Configurações → Conexões a "
                "Bancos...) ou restaure o arquivo.")
        return
    if not caminho.parent.exists():
        rel.add("erro", "Pasta do banco SQLite inexistente",
                str(caminho.parent), "Crie a pasta antes de usar esta conexão.")
        return
    rel.add("ok", "Banco SQLite acessível",
            f"{caminho.name} ({caminho.stat().st_size // 1024} KB)")


def _verificar_odbc(rel, cfg):
    driver = cfg.get("driver") or ""
    disponiveis = _drivers_odbc()
    if not disponiveis:
        rel.add("erro", "pyodbc ou drivers ODBC indisponíveis",
                "nenhum driver listado",
                "Instale 'ODBC Driver 18 for SQL Server' e rode o app com o "
                "mesmo interpretador Python.")
        return False
    if driver and driver in disponiveis:
        rel.add("ok", "Driver ODBC presente", driver)
        return True
    candidatos = [d for d in disponiveis if "SQL Server" in d]
    if candidatos:
        rel.add("aviso", "Driver do cadastro não encontrado",
                f"'{driver}' não instalado",
                f"Disponíveis nesta máquina: {', '.join(candidatos)}. "
                f"Ajuste o campo driver da conexão.")
        return True
    rel.add("erro", "Nenhum driver de SQL Server instalado",
            ", ".join(disponiveis[:5]),
            "Instale o 'ODBC Driver 18 for SQL Server'.")
    return False


def _verificar_tcp(rel, cfg):
    host = cfg.get("host") or ""
    maquina, porta_explicita = _alvo_tcp(host)
    if "\\" in host:
        rel.add("ok", "Instância nomeada (porta via SQL Browser)",
                host,
                "Sem teste de porta fixa: o SQL Browser resolve a porta "
                "dinâmica. Mantenha o serviço SQLBrowser em execução.")
        return True
    porta = porta_explicita or cfg.get("porta") or 1433
    inicio = time.perf_counter()
    try:
        with socket.create_connection((maquina, int(porta)),
                                      timeout=TIMEOUT_REDE):
            pass
        ms = int((time.perf_counter() - inicio) * 1000)
        rel.add("ok", "Rede alcançável",
                f"{maquina}:{porta} respondeu em {ms} ms")
        return True
    except OSError as e:
        rel.add("erro", "Rede inalcançável", f"{maquina}:{porta} — {e}",
                "Confira, nesta ordem:\n"
                "1. Serviço do SQL Server em execução;\n"
                "2. TCP/IP habilitado na instância (SQL Server Configuration "
                "Manager → Protocolos → TCP/IP);\n"
                "3. Porta do cadastro igual à porta real da instância;\n"
                "4. Firewall liberando a porta.")
        return False


def _verificar_login(rel, cfg):
    try:
        import pyodbc
    except Exception as e:
        rel.add("erro", "pyodbc não disponível", str(e))
        return False
    driver = cfg.get("driver") or "ODBC Driver 18 for SQL Server"
    servidor = montar_servidor(cfg.get("host"), cfg.get("porta"))
    senha = _senha_da_conexao(cfg)
    if not senha:
        rel.add("aviso", "Senha não cadastrada",
                "o campo senha está vazio no cofre",
                "Informe a senha em Configurações → Conexões a Bancos...")
    conn_str = (
        f"DRIVER={{{driver}}};SERVER={servidor};DATABASE={cfg.get('banco')};"
        f"UID={cfg.get('usuario')};PWD={senha};TrustServerCertificate=yes"
    )
    try:
        conn = pyodbc.connect(conn_str, timeout=TIMEOUT_LOGIN)
    except Exception as e:
        causa, acao = diagnosticar(e)
        rel.add("erro", causa, str(e).splitlines()[0][:180], acao)
        return False
    try:
        cur = conn.cursor()
        cur.execute("SELECT DB_NAME(), SUSER_NAME()")
        banco, login = cur.fetchone()
        rel.add("ok", "Login autenticado",
                f"{login} abriu {banco}")
        try:
            cur.execute(
                "SELECT IS_ROLEMEMBER('db_owner'), "
                "IS_ROLEMEMBER('db_datareader'), "
                "IS_ROLEMEMBER('db_datawriter'), "
                "IS_ROLEMEMBER('db_ddladmin')"
            )
            owner, reader, writer, ddl = cur.fetchone()
        except Exception:
            owner = reader = writer = ddl = None
    finally:
        conn.close()

    if owner == 1:
        rel.add("ok", "Permissões suficientes", "db_owner")
    elif ddl == 1 and reader == 1 and writer == 1:
        rel.add("ok", "Permissões suficientes",
                "db_ddladmin + leitura/escrita")
    elif reader == 0 or writer == 0:
        rel.add("erro", "Permissão negada nas tabelas (erro 229 ao abrir abas)",
                f"db_owner={owner} reader={reader} writer={writer} ddl={ddl}",
                "Conceda o papel (o app roda ALTER TABLE nas migrações):\n"
                f"  USE {banco};\n  ALTER ROLE db_owner ADD MEMBER {login};\n"
                "Se o usuário não existir no banco:\n"
                f"  CREATE USER {login} FOR LOGIN {login};\n"
                f"  ALTER ROLE db_owner ADD MEMBER {login};")
    else:
        rel.add("aviso", "Leitura/escrita OK, sem permissão de DDL",
                f"db_owner={owner} ddl={ddl}",
                "As abas abrem, mas migrações de schema podem falhar:\n"
                f"  USE {banco};\n  ALTER ROLE db_owner ADD MEMBER {login};")
    return True


def verificar(conexao_id=None, testar_login=True):
    """Executa a pré-verificação completa e devolve um Relatorio."""
    rel = Relatorio()
    if not _verificar_config(rel):
        return rel

    cfg, em_memoria = _conexao_efetiva(conexao_id)
    rel.conexao = cfg or {}

    if not cfg:
        if em_memoria:
            rel.add("aviso", "Sem conexão configurada — dados em memória",
                    "nada será gravado em disco ao fechar o app",
                    "Selecione um cliente no rodapé ou cadastre a conexão em "
                    "Configurações → Conexões a Bancos...")
        else:
            rel.add("erro", "Nenhuma conexão selecionada",
                    "a sessão caiu para o banco temporário",
                    "Use Configurações → Trocar Conexão... e escolha uma "
                    "conexão válida.")
        return rel

    tipo = (cfg.get("tipo") or "").lower()
    if tipo == "sqlite":
        _verificar_sqlite(rel, cfg)
        return rel
    if tipo != "sqlserver":
        rel.add("aviso", "Tipo de conexão não reconhecido", tipo,
                "Use 'sqlite' ou 'sqlserver' no cadastro da conexão.")
        return rel

    if not _verificar_odbc(rel, cfg):
        return rel
    rede_ok = _verificar_tcp(rel, cfg)
    if testar_login and rede_ok:
        _verificar_login(rel, cfg)
    return rel


# ------------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Pré-verificação de conexão do Gerenciador de Testes.")
    ap.add_argument("--id", type=int, dest="conexao_id",
                    help="Testa uma conexão específica do config.db")
    ap.add_argument("--sem-login", action="store_true",
                    help="Pula o teste de autenticação (só rede/driver)")
    args = ap.parse_args(argv)

    rel = verificar(conexao_id=args.conexao_id,
                    testar_login=not args.sem_login)
    print(rel.texto())
    return 0 if rel.ok else 1


if __name__ == "__main__":
    sys.exit(main())
