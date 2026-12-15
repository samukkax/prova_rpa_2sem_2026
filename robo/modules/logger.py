"""Configuracao de logs rotativos e mascaramento de e-mails."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(threadName)s | %(message)s"
MAX_BYTES = 1 * 1024 * 1024
BACKUP_COUNT = 3


def mascarar_email(email: str) -> str:
    """Mascara um e-mail preservando o primeiro caractere e o dominio."""
    texto = (email or "").strip()
    if "@" not in texto:
        return "***" if texto else ""
    usuario, dominio = texto.split("@", 1)
    prefixo = usuario[:1] if usuario else "*"
    return f"{prefixo}***@{dominio}"


def configurar_logger(log_file: Path, nome: str = "contafacil_rpa") -> logging.Logger:
    """Cria logger com rotacao de arquivo e saida no console."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(nome)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger
    fmt = logging.Formatter(LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(str(log_file), maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8")
    ch = logging.StreamHandler()
    for handler in (fh, ch):
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    return logger
