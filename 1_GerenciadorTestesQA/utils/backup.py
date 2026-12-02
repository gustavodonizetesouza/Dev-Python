"""Backup dos bancos locais: configuração + SQLite por cliente.

- data/gerenciador_config.db  ->  data/backups/config_AAAA-MM-DD.db
- cada data/<cliente>.db      ->  data/backups/<cliente>_AAAA-MM-DD.db
- Retenção configurável (padrão 30 dias), aplicada por data no nome
- Um backup por dia: se o arquivo do dia existe, é ignorado (idempotente)
- Cópia a quente pela API sqlite3.backup(): copiar o .db com shutil enquanto
  o app grava pode gerar backup corrompido
- NUNCA levanta exceção para o chamador: devolve ResultadoBackup com .erros,

Uso no terminal:
    py -m utils.backup
    py -m utils.backup --retencao 60
    py -m utils.backup --somente-config
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_DADOS = BASE_DIR / "data"
PASTA_BACKUPS = PASTA_DADOS / "backups"
ARQUIVO_CONFIG = "gerenciador_config.db"
RETENCAO_PADRAO = 30


class ResultadoBackup:
    """Resumo de uma execução de backup."""

    def __init__(self, pasta):
        self.pasta = Path(pasta)
        self.copiados = []    # [(origem, destino)]
        self.ignorados = []   # [(origem, motivo)]
        self.removidos = []   # [nome]
        self.erros = []       # [(origem, mensagem)]

    @property
    def sucesso(self):
        return not self.erros

    @property
    def total_copiado_kb(self):
        total = 0
        for _, destino in self.copiados:
            try:
                total += Path(destino).stat().st_size // 1024
            except OSError:
                pass
        return total

    def relatorio(self):
        linhas = [f"Backup em: {self.pasta}"]
        for origem, destino in self.copiados:
            linhas.append(
                f"  [OK]    {Path(origem).name} -> {Path(destino).name}")
        for origem, motivo in self.ignorados:
            linhas.append(f"  [PULOU] {Path(origem).name}: {motivo}")
        for nome in self.removidos:
            linhas.append(f"  [LIMPOU] {nome} (fora da retenção)")
        for origem, erro in self.erros:
            linhas.append(f"  [ERRO]  {Path(origem).name}: {erro}")
        linhas.append(
            f"Resumo: {len(self.copiados)} copiado(s), "
            f"{self.total_copiado_kb} KB, {len(self.ignorados)} ignorado(s), "
            f"{len(self.removidos)} removido(s), {len(self.erros)} erro(s)"
        )
        return "\n".join(linhas)


def _copiar_sqlite(origem: Path, destino: Path):
    """Cópia consistente de um banco SQLite (hot copy).

    Usa a API oficial de backup do sqlite3. Cai para shutil.copy2 apenas se a
    API falhar (arquivo sem cabeçalho SQLite válido, por exemplo).
    """
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.unlink()
    try:
        origem_conn = sqlite3.connect(f"file:{origem.as_posix()}?mode=ro",
                                      uri=True)
        try:
            destino_conn = sqlite3.connect(str(destino))
            try:
                origem_conn.backup(destino_conn)
            finally:
                destino_conn.close()
        finally:
            origem_conn.close()
    except sqlite3.Error:
        shutil.copy2(origem, destino)


def _nome_backup(base: str, dia: date):
    return f"{base}_{dia.isoformat()}.db"


def _limpar_antigos(pasta: Path, retencao_dias: int, hoje: date):
    """Remove backups com data no nome mais antiga que a retenção."""
    removidos = []
    if not pasta.exists() or retencao_dias <= 0:
        return removidos
    limite = hoje - timedelta(days=retencao_dias)
    for arquivo in pasta.glob("*.db"):
        nome = arquivo.stem
        if "_" not in nome:
            continue
        data_txt = nome.rsplit("_", 1)[-1]
        try:
            dia = date.fromisoformat(data_txt)
        except ValueError:
            continue
        if dia < limite:
            try:
                arquivo.unlink()
                removidos.append(arquivo.name)
            except OSError:
                pass
    return removidos


def _bancos_de_cliente(pasta_dados: Path):
    """Lista os .db de cliente em data/, excluindo o de configuração."""
    if not pasta_dados.exists():
        return []
    return [
        arq for arq in sorted(pasta_dados.glob("*.db"))
        if arq.name != ARQUIVO_CONFIG and arq.is_file()
    ]


def executar_backup(pasta_dados=None, pasta_backups=None,
                    retencao_dias=RETENCAO_PADRAO,
                    incluir_bancos_clientes=True,
                    hoje=None):
    """Executa o backup e devolve ResultadoBackup. Nunca levanta exceção."""
    pasta_dados = Path(pasta_dados or PASTA_DADOS)
    pasta_backups = Path(pasta_backups or pasta_dados / "backups")
    hoje = hoje or date.today()
    resultado = ResultadoBackup(pasta_backups)

    try:
        pasta_backups.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        resultado.erros.append(
            (str(pasta_backups), f"não foi possível criar a pasta: {e}"))
        return resultado

    config = pasta_dados / ARQUIVO_CONFIG
    if not config.exists():
        resultado.ignorados.append(
            (str(config), "arquivo de configuração inexistente"))
    else:
        destino = pasta_backups / _nome_backup("config", hoje)
        if destino.exists():
            resultado.ignorados.append(
                (str(config), "backup do dia já existe"))
        else:
            try:
                _copiar_sqlite(config, destino)
                resultado.copiados.append((str(config), str(destino)))
            except Exception as e:
                resultado.erros.append((str(config), str(e)))

    if incluir_bancos_clientes:
        for banco in _bancos_de_cliente(pasta_dados):
            destino = pasta_backups / _nome_backup(banco.stem, hoje)
            if destino.exists():
                resultado.ignorados.append(
                    (str(banco), "backup do dia já existe"))
                continue
            try:
                _copiar_sqlite(banco, destino)
                resultado.copiados.append((str(banco), str(destino)))
            except Exception as e:
                resultado.erros.append((str(banco), str(e)))

    resultado.removidos = _limpar_antigos(pasta_backups, retencao_dias, hoje)
    return resultado


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backup dos bancos locais.")
    ap.add_argument("--retencao", type=int, default=RETENCAO_PADRAO,
                    help=f"Dias de retenção (padrão {RETENCAO_PADRAO})")
    ap.add_argument("--somente-config", action="store_true",
                    help="Faz backup apenas do gerenciador_config.db")
    args = ap.parse_args(argv)
    resultado = executar_backup(
        retencao_dias=args.retencao,
        incluir_bancos_clientes=not args.somente_config,
    )
    print(resultado.relatorio())
    return 0 if resultado.sucesso else 1


if __name__ == "__main__":
    sys.exit(main())
