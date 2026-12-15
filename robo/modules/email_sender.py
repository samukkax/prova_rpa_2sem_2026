"""Montagem e envio do e-mail de resumo da execucao via SMTP."""

from __future__ import annotations

import csv
import logging
import smtplib
from collections import Counter
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import pandas as pd
from config.settings import Config
from modules.logger import mascarar_email

ASSUNTO_PADRAO = "[RPA ContaFacil] Resumo da execucao"


def _contar_csv_por_coluna(caminho: Path, coluna: str) -> Counter[str]:
    """Conta ocorrencias por valor de uma coluna em um arquivo CSV."""
    contagem: Counter[str] = Counter()
    if not caminho.exists():
        return contagem
    with open(caminho, "r", encoding="utf-8", newline="") as fh:
        for linha in csv.DictReader(fh):
            contagem[linha.get(coluna, "").strip()] += 1
    return contagem


def _contar_linhas_csv(caminho: Path) -> int:
    """Retorna a quantidade de registros de dados em um arquivo CSV."""
    if not caminho.exists():
        return 0
    with open(caminho, "r", encoding="utf-8", newline="") as fh:
        return sum(1 for _ in csv.DictReader(fh))


def _contar_abas_excel(caminho: Path) -> dict[str, int]:
    """Conta o numero de linhas nas abas principais do relatorio de faturas."""
    totais = {"faturas": 0, "pendencias": 0, "anomalias": 0}
    if not caminho.exists():
        return totais
    for aba in totais:
        try:
            totais[aba] = len(pd.read_excel(caminho, sheet_name=aba))
        except Exception:
            totais[aba] = 0
    return totais


def _formatar_contagem(contagem: Counter[str]) -> str:
    """Formata um Counter em linhas legiveis para o corpo do e-mail."""
    if not contagem:
        return "  - Nenhum registro"
    return "\n".join(f"  - {chave}: {qtd}" for chave, qtd in sorted(contagem.items()))


def montar_corpo_resumo(saida_dir: Path) -> str:
    """Coleta metricas dos arquivos de saida e monta o texto do resumo."""
    lotes = _contar_csv_por_coluna(saida_dir / "lote_resultado.csv", "status")
    erp = _contar_csv_por_coluna(saida_dir / "lancamentos_erp.csv", "status")
    portal = _contar_csv_por_coluna(saida_dir / "portal_aprovacoes.csv", "status")
    catalogo_qtd = _contar_linhas_csv(saida_dir / "catalogo.csv")
    excel = _contar_abas_excel(saida_dir / "relatorio_faturas.xlsx")
    linhas = [
        "Resumo da execucao do robo de Contas a Pagar - ContaFacil BPO",
        "",
        "1. Pagamentos em lote por status:",
        _formatar_contagem(lotes),
        "",
        "2. Faturas (PDF / Excel / ERP):",
        f"  - Faturas lidas: {excel['faturas']}",
        f"  - Pendencias de leitura: {excel['pendencias']}",
        f"  - Anomalias detectadas: {excel['anomalias']}",
    ]
    linhas.extend([
        "  - Lancamentos no ERP por status:",
        _formatar_contagem(erp),
        "",
        "3. Aprovacoes no Portal de Fornecedores:",
        _formatar_contagem(portal),
        "",
        f"4. Produtos coletados no catalogo: {catalogo_qtd}",
    ])
    return "\n".join(linhas)


def montar_mensagem_email(cfg: Config, corpo: str, anexo: Path) -> MIMEMultipart:
    """Constroi a mensagem MIME com o corpo de resumo e o Excel em anexo."""
    msg = MIMEMultipart()
    msg["From"] = cfg.email_remetente
    msg["To"] = cfg.email_destinatario
    msg["Subject"] = f"{ASSUNTO_PADRAO} - {cfg.bot_name}"
    msg.attach(MIMEText(corpo, "plain", "utf-8"))
    if anexo.exists():
        parte = MIMEBase("application", "octet-stream")
        with open(anexo, "rb") as fh:
            parte.set_payload(fh.read())
        encoders.encode_base64(parte)
        parte.add_header("Content-Disposition", f'attachment; filename="{anexo.name}"')
        msg.attach(parte)
    return msg


def executar_email(cfg: Config, logger: logging.Logger) -> None:
    """Monta e envia o e-mail de resumo com anexo ao servidor SMTP configurado."""
    anexo = cfg.saida_dir / "relatorio_faturas.xlsx"
    corpo = montar_corpo_resumo(cfg.saida_dir)
    msg = montar_mensagem_email(cfg, corpo, anexo)
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=cfg.timeout_segundos) as smtp:
        smtp.ehlo()
        if cfg.smtp_use_tls:
            smtp.starttls()
            smtp.ehlo()
        if cfg.smtp_usuario and cfg.smtp_senha:
            smtp.login(cfg.smtp_usuario, cfg.smtp_senha)
        smtp.send_message(msg)
    logger.info(
        "[EMAIL] Resumo enviado para %s (anexo=%s).",
        mascarar_email(cfg.email_destinatario),
        anexo.name if anexo.exists() else "nenhum",
    )
