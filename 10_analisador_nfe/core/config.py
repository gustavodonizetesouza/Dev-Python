"""Caminhos e configuração persistida da aplicação.

Concentra o que precisa sobreviver ao fechamento do app: última pasta de
XMLs, CNPJs cadastrados e qual está selecionado para análise. Não importa
nada de UI, para ser reaproveitado no backend web do Gestor Essencial.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_DADOS = BASE_DIR / "dados"
PASTA_RELATORIOS = BASE_DIR / "relatorios"
ARQ_CONFIG = PASTA_DADOS / "config.json"
ARQ_BANCO = PASTA_DADOS / "cache_nfe.sqlite3"

CHAVE_PASTA = "pasta_xml"
CHAVE_CNPJS = "cnpjs"
CHAVE_ATIVO = "cnpj_ativo"


def garantir_pastas() -> None:
    """Cria as pastas de trabalho se não existirem."""
    PASTA_DADOS.mkdir(parents=True, exist_ok=True)
    PASTA_RELATORIOS.mkdir(parents=True, exist_ok=True)


def carregar() -> dict:
    """Lê o config.json; devolve {} em qualquer falha."""
    garantir_pastas()
    if not ARQ_CONFIG.exists():
        return {}
    try:
        dados = json.loads(ARQ_CONFIG.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return dados if isinstance(dados, dict) else {}


def salvar(dados: dict) -> None:
    garantir_pastas()
    ARQ_CONFIG.write_text(
        json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------- #
# pasta dos XMLs
# --------------------------------------------------------------------------- #
def pasta_padrao() -> str:
    """Última pasta de XMLs utilizada."""
    return str(carregar().get(CHAVE_PASTA, ""))


def salvar_pasta(caminho: str) -> None:
    dados = carregar()
    dados[CHAVE_PASTA] = str(caminho)
    salvar(dados)


# --------------------------------------------------------------------------- #
# empresas monitoradas (CNPJ/CPF)
# --------------------------------------------------------------------------- #
def normalizar_doc(valor) -> str:
    """Devolve só os dígitos de um CNPJ ou CPF, com ou sem máscara."""
    if valor is None:
        return ""
    return re.sub(r"\D", "", str(valor))


def formatar_doc(valor) -> str:
    """Aplica máscara de CNPJ (14) ou CPF (11); devolve cru se não bater."""
    digitos = normalizar_doc(valor)
    if len(digitos) == 14:
        return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return digitos


def _registros_validos(itens) -> list[dict]:
    """Normaliza, valida (11 ou 14 dígitos) e elimina duplicatas."""
    if not isinstance(itens, list):
        return []
    vistos: set[str] = set()
    saida: list[dict] = []
    for item in itens:
        if isinstance(item, dict):
            cnpj = normalizar_doc(item.get("cnpj"))
            apelido = str(item.get("apelido") or "").strip()
        else:
            cnpj = normalizar_doc(item)
            apelido = ""
        if len(cnpj) not in (11, 14) or cnpj in vistos:
            continue
        vistos.add(cnpj)
        saida.append({"cnpj": cnpj, "apelido": apelido})
    return saida


def listar_cnpjs() -> list[dict]:
    """Empresas cadastradas: [{'cnpj': '14 dígitos', 'apelido': '...'}]"""
    return _registros_validos(carregar().get(CHAVE_CNPJS))


def adicionar_cnpj(cnpj, apelido: str = "") -> tuple[bool, str]:
    """Cadastra uma empresa. Retorna (sucesso, mensagem)."""
    documento = normalizar_doc(cnpj)
    if len(documento) not in (11, 14):
        return False, "Informe um CNPJ (14 dígitos) ou CPF (11 dígitos)."

    dados = carregar()
    registros = _registros_validos(dados.get(CHAVE_CNPJS))
    if any(r["cnpj"] == documento for r in registros):
        return False, "Este documento já está cadastrado."

    registros.append({"cnpj": documento, "apelido": str(apelido).strip()})
    dados[CHAVE_CNPJS] = registros
    if not dados.get(CHAVE_ATIVO):
        dados[CHAVE_ATIVO] = documento
    salvar(dados)
    return True, "Empresa cadastrada."


def remover_cnpj(cnpj) -> bool:
    """Remove uma empresa e ajusta o CNPJ ativo, se necessário."""
    documento = normalizar_doc(cnpj)
    dados = carregar()
    registros = [r for r in _registros_validos(
        dados.get(CHAVE_CNPJS)) if r["cnpj"] != documento]
    if len(registros) == len(_registros_validos(dados.get(CHAVE_CNPJS))):
        return False

    dados[CHAVE_CNPJS] = registros
    if normalizar_doc(dados.get(CHAVE_ATIVO)) == documento:
        dados[CHAVE_ATIVO] = registros[0]["cnpj"] if registros else ""
    salvar(dados)
    return True


def cnpj_ativo() -> str:
    """Documento selecionado para análise; cai no primeiro da lista."""
    dados = carregar()
    ativo = normalizar_doc(dados.get(CHAVE_ATIVO))
    registros = _registros_validos(dados.get(CHAVE_CNPJS))
    if any(r["cnpj"] == ativo for r in registros):
        return ativo
    return registros[0]["cnpj"] if registros else ""


def definir_cnpj_ativo(cnpj) -> None:
    dados = carregar()
    dados[CHAVE_ATIVO] = normalizar_doc(cnpj)
    salvar(dados)


def rotulo_doc(cnpj) -> str:
    """'Apelido · 12.345.678/0001-99' para exibir em combo."""
    documento = normalizar_doc(cnpj)
    for registro in listar_cnpjs():
        if registro["cnpj"] == documento:
            mascara = formatar_doc(documento)
            return f"{registro['apelido']} · {mascara}" if registro["apelido"] else mascara
    return formatar_doc(documento) if documento else "(nenhuma empresa)"
