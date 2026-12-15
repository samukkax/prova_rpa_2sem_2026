"""Envio concorrente de faturas para a API do ERP com fila e retentativa."""

from __future__ import annotations

import csv
import logging
import queue
import threading
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from config.settings import Config
from modules.estado import GerenciadorEstado

COLUNAS_ERP = ["numero", "status", "id_erp", "tentativas"]


class _ErroTemporarioERP(Exception):
    """Sinaliza instabilidade temporaria (HTTP 503 ou falha de conexao)."""


def carregar_faturas_excel(caminho_xlsx: Path) -> list[dict[str, Any]]:
    """Carrega a aba faturas do relatorio Excel preservando tipos esperados."""
    if not caminho_xlsx.exists():
        return []
    df = pd.read_excel(
        caminho_xlsx,
        sheet_name="faturas",
        dtype={"numero": str, "documento": str, "vencimento": str},
    )
    return df.to_dict(orient="records")


def _postar_uma_vez(payload: dict[str, Any], cfg: Config) -> tuple[str, str]:
    """Envia um unico POST para a API do ERP e interpreta o status HTTP."""
    headers = {"Authorization": f"Bearer {cfg.erp_api_token}"}
    try:
        resp = requests.post(
            cfg.erp_api_url, json=payload, headers=headers, timeout=cfg.timeout_segundos
        )
    except requests.RequestException as exc:
        raise _ErroTemporarioERP(str(exc)) from exc
    if resp.status_code == 503:
        raise _ErroTemporarioERP("ERP temporariamente indisponivel (503)")
    if resp.status_code == 201:
        return "LANCADO", str(resp.json().get("id_erp", ""))
    if resp.status_code == 409:
        return "JA_LANCADO", ""
    return "FALHA", ""


def enviar_fatura_com_retry(
    payload: dict[str, Any], cfg: Config, logger: logging.Logger
) -> tuple[str, str, int]:
    """Executa o envio com backoff exponencial somente em falhas temporarias."""
    tentativas = 0
    controlador = Retrying(
        stop=stop_after_attempt(cfg.max_retries),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type(_ErroTemporarioERP),
        reraise=True,
    )
    try:
        for tentativa in controlador:
            with tentativa:
                tentativas = tentativa.retry_state.attempt_number
                status, id_erp = _postar_uma_vez(payload, cfg)
                return status, id_erp, tentativas
    except _ErroTemporarioERP as exc:
        logger.error("[ERP] %s esgotou tentativas (%d): %s", payload["numero"], tentativas, exc)
    return "FALHA", "", tentativas


def _processar_item_erp(
    fatura: dict[str, Any], cfg: Config, estado: GerenciadorEstado, logger: logging.Logger
) -> dict[str, Any]:
    """Processa uma fatura verificando idempotencia no estado antes de enviar."""
    numero = str(fatura["numero"]).strip()
    salvo = estado.obter_erp(numero)
    if salvo is not None:
        logger.info("[ERP] %s ja concluida no estado local (0 tentativas).", numero)
        return {"numero": numero, "status": "JA_LANCADO", "id_erp": salvo.get("id_erp", ""), "tentativas": 0}
    payload = {
        "numero": numero,
        "documento": str(fatura["documento"]).strip(),
        "vencimento": str(fatura["vencimento"]).strip(),
        "valor_brl": round(float(fatura["valor_brl"]), 2),
    }
    status, id_erp, tentativas = enviar_fatura_com_retry(payload, cfg, logger)
    if status in {"LANCADO", "JA_LANCADO"}:
        estado.registrar_erp(numero, id_erp)
    logger.info("[ERP] %s -> status=%s id=%s tentativas=%d", numero, status, id_erp or "-", tentativas)
    return {"numero": numero, "status": status, "id_erp": id_erp, "tentativas": tentativas}


def _worker(
    fila: queue.Queue[dict[str, Any] | None],
    resultados: list[dict[str, Any]],
    lock: threading.Lock,
    cfg: Config,
    estado: GerenciadorEstado,
    logger: logging.Logger,
) -> None:
    """Consome faturas da fila ate receber o sentinela de encerramento."""
    while True:
        item = fila.get()
        try:
            if item is None:
                break
            reg = _processar_item_erp(item, cfg, estado, logger)
            with lock:
                resultados.append(reg)
        finally:
            fila.task_done()


def salvar_lancamentos_csv(registros: list[dict[str, Any]], destino: Path) -> None:
    """Ordena os lancamentos por numero e grava lancamentos_erp.csv."""
    ordenados = sorted(registros, key=lambda x: str(x["numero"]))
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as fh:
        escritor = csv.DictWriter(fh, fieldnames=COLUNAS_ERP, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(ordenados)


def executar_erp(
    cfg: Config, estado: GerenciadorEstado, logger: logging.Logger
) -> list[dict[str, Any]]:
    """Enfileira as faturas do relatorio e coordena os workers de lancamento."""
    faturas = carregar_faturas_excel(cfg.saida_dir / "relatorio_faturas.xlsx")
    fila: queue.Queue[dict[str, Any] | None] = queue.Queue()
    resultados: list[dict[str, Any]] = []
    lock = threading.Lock()
    threads = [
        threading.Thread(
            target=_worker,
            name=f"ERPWorker-{i}",
            args=(fila, resultados, lock, cfg, estado, logger),
            daemon=True,
        )
        for i in range(1, cfg.erp_workers + 1)
    ]
    for t in threads:
        t.start()
    for fatura in faturas:
        fila.put(fatura)
    for _ in threads:
        fila.put(None)
    fila.join()
    for t in threads:
        t.join()
    destino = cfg.saida_dir / "lancamentos_erp.csv"
    salvar_lancamentos_csv(resultados, destino)
    logger.info("Lancamentos ERP salvos em '%s' (%d itens).", destino, len(resultados))
    return sorted(resultados, key=lambda x: str(x["numero"]))
