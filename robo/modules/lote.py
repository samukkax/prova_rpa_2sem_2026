"""Normalizacao, validacao e classificacao de lotes de pagamento."""

from __future__ import annotations

import csv
import logging
import math
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
from config.settings import Config

COLUNAS_SAIDA = ["lote", "id_pagamento", "cnpj", "valor", "vencimento", "status"]
PESOS_DV1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
PESOS_DV2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def apenas_digitos(texto: str) -> str:
    """Remove caracteres nao numericos de uma string."""
    return re.sub(r"\D", "", texto or "")


def _calcular_digito_cnpj(base: str, pesos: tuple[int, ...]) -> str:
    """Calcula um digito verificador de CNPJ pelo modulo 11."""
    soma = sum(int(d) * p for d, p in zip(base, pesos))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def validar_cnpj(cnpj_bruto: str) -> bool:
    """Valida CNPJ verificando 14 digitos e os dois digitos verificadores."""
    digitos = apenas_digitos(cnpj_bruto)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False
    dv1 = _calcular_digito_cnpj(digitos[:12], PESOS_DV1)
    dv2 = _calcular_digito_cnpj(digitos[:12] + dv1, PESOS_DV2)
    return digitos[-2:] == dv1 + dv2


def formatar_cnpj(cnpj_bruto: str) -> str:
    """Aplica mascara 00.000.000/0000-00 a um CNPJ de 14 digitos."""
    d = apenas_digitos(cnpj_bruto)
    if len(d) != 14:
        return (cnpj_bruto or "").strip()
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def normalizar_valor(valor_bruto: str) -> float | None:
    """Converte string monetaria para float arredondado ou None se invalida."""
    texto = (valor_bruto or "").strip()
    if not texto:
        return None
    limpo = re.sub(r"(?i)^R\$\s*", "", texto).replace(" ", "")
    if not limpo:
        return None
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        numero = float(limpo)
    except ValueError:
        return None
    return round(numero, 2) if math.isfinite(numero) else None


def normalizar_data(data_bruta: str) -> str | None:
    """Converte datas dd/mm/aaaa ou aaaa-mm-dd para dd/mm/aaaa."""
    texto = (data_bruta or "").strip()
    if not texto:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def carregar_categorias_fornecedores(caminho_xlsx: Path) -> dict[str, str]:
    """Mapeia CNPJ (somente digitos) para categoria a partir da planilha."""
    if not caminho_xlsx.exists():
        return {}
    df = pd.read_excel(caminho_xlsx, dtype=str)
    categorias: dict[str, str] = {}
    for _, linha in df.iterrows():
        doc = apenas_digitos(str(linha.get("documento", "")))
        cat = str(linha.get("categoria", "")).strip()
        if len(doc) == 14 and cat:
            categorias[doc] = cat
    return categorias


def _montar_registro(
    lote: str, id_pag: str, cnpj: str, valor: str, venc: str, status: str
) -> dict[str, str]:
    """Cria o dicionario padronizado de um registro de lote."""
    return {
        "lote": lote,
        "id_pagamento": id_pag,
        "cnpj": cnpj,
        "valor": valor,
        "vencimento": venc,
        "status": status,
    }


def _registrar_log_status(logger: logging.Logger | None, reg: dict[str, str]) -> None:
    """Registra no log o status atribuido a um pagamento."""
    if logger is None:
        return
    msg = (
        f"[LOTE] {reg['lote']} | {reg['id_pagamento']} | "
        f"status={reg['status']} | valor={reg['valor'] or 'N/A'}"
    )
    if reg["status"] in {"AUDITORIA", "REJEITADO_CADASTRO"}:
        logger.warning(msg)
    elif reg["status"] == "ERRO_CRITICO":
        logger.error(msg)
    else:
        logger.info(msg)


def _marcar_nao_processados(
    nome_lote: str, restantes: list[dict[str, str]], logger: logging.Logger | None
) -> list[dict[str, str]]:
    """Marca como NAO_PROCESSADO as linhas restantes apos erro critico."""
    pendentes: list[dict[str, str]] = []
    for linha in restantes:
        id_pag = (linha.get("id_pagamento") or "").strip()
        reg = _montar_registro(nome_lote, id_pag, "", "", "", "NAO_PROCESSADO")
        pendentes.append(reg)
        _registrar_log_status(logger, reg)
    return pendentes


def processar_linhas_lote(
    nome_lote: str,
    linhas: list[dict[str, str]],
    categorias: dict[str, str],
    limite_alcada: float,
    limite_marketing: float,
    logger: logging.Logger | None = None,
) -> list[dict[str, str]]:
    """Aplica as regras de classificacao linha a linha em um lote."""
    resultados: list[dict[str, str]] = []
    interrupcao: int | None = None
    for idx, linha in enumerate(linhas):
        id_pag = (linha.get("id_pagamento") or "").strip()
        cnpj_raw = (linha.get("cnpj_fornecedor") or "").strip()
        valor = normalizar_valor(linha.get("valor") or "")
        if valor is None or valor <= 0:
            reg = _montar_registro(nome_lote, id_pag, "", "", "", "ERRO_CRITICO")
            resultados.append(reg)
            _registrar_log_status(logger, reg)
            interrupcao = idx
            break
        v_fmt = f"{valor:.2f}"
        venc = normalizar_data(linha.get("vencimento") or "") or (linha.get("vencimento") or "").strip()
        if not validar_cnpj(cnpj_raw):
            reg = _montar_registro(nome_lote, id_pag, cnpj_raw, v_fmt, venc, "REJEITADO_CADASTRO")
            resultados.append(reg)
            _registrar_log_status(logger, reg)
            continue
        cnpj_fmt = formatar_cnpj(cnpj_raw)
        cat = categorias.get(apenas_digitos(cnpj_raw), "").lower()
        if valor > limite_alcada or (cat == "marketing" and valor > limite_marketing):
            reg = _montar_registro(nome_lote, id_pag, cnpj_fmt, v_fmt, venc, "AUDITORIA")
            resultados.append(reg)
            _registrar_log_status(logger, reg)
            continue
        reg = _montar_registro(nome_lote, id_pag, cnpj_fmt, v_fmt, venc, "APROVADO")
        resultados.append(reg)
        _registrar_log_status(logger, reg)
    if interrupcao is not None:
        resultados.extend(_marcar_nao_processados(nome_lote, linhas[interrupcao + 1:], logger))
    return resultados


def ler_e_processar_arquivo_lote(
    caminho_csv: Path,
    categorias: dict[str, str],
    limite_alcada: float,
    limite_marketing: float,
    logger: logging.Logger,
) -> list[dict[str, str]]:
    """Abre um CSV de lote e processa suas linhas tratando erros de leitura."""
    resultados: list[dict[str, str]] = []
    try:
        with open(caminho_csv, "r", encoding="utf-8", newline="") as fh:
            linhas = list(csv.DictReader(fh, delimiter=";"))
        resultados = processar_linhas_lote(
            caminho_csv.stem, linhas, categorias, limite_alcada, limite_marketing, logger
        )
    except (FileNotFoundError, PermissionError, UnicodeDecodeError, csv.Error, OSError) as exc:
        logger.error("Erro ao ler arquivo de lote '%s': %s", caminho_csv, exc)
    finally:
        logger.info("Fim da tentativa de processamento do lote '%s'.", caminho_csv.name)
    return resultados


def salvar_resultado_lotes(registros: list[dict[str, str]], destino: Path) -> None:
    """Grava o resultado consolidado dos lotes em CSV UTF-8."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as fh:
        escritor = csv.DictWriter(fh, fieldnames=COLUNAS_SAIDA, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(registros)


def executar_lotes(cfg: Config, logger: logging.Logger) -> list[dict[str, str]]:
    """Processa todos os CSVs de lote e gera lote_resultado.csv."""
    categorias = carregar_categorias_fornecedores(cfg.fornecedores_xlsx)
    arquivos = sorted(cfg.lotes_dir.glob("*.csv")) if cfg.lotes_dir.exists() else []
    if not arquivos:
        logger.error("Nenhum arquivo de lote encontrado em '%s'.", cfg.lotes_dir)
    todos: list[dict[str, str]] = []
    for arq in arquivos:
        todos.extend(ler_e_processar_arquivo_lote(arq, categorias, cfg.limite_alcada, cfg.limite_marketing, logger))
    destino = cfg.saida_dir / "lote_resultado.csv"
    salvar_resultado_lotes(todos, destino)
    logger.info("Lotes salvos em '%s' (%d registros).", destino, len(todos))
    return todos
