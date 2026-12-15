"""Persistencia atomica e thread-safe do estado de execucao."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def _estado_inicial() -> dict[str, Any]:
    """Retorna a estrutura vazia padrao do estado."""
    return {"erp_lancados": {}, "portal_aprovacoes": {}, "desktop_lancados": []}


class GerenciadorEstado:
    """Gerencia leitura e gravacao incremental do arquivo estado.json."""

    def __init__(self, caminho: Path) -> None:
        self.caminho = caminho
        self._lock = threading.Lock()
        self._dados = self._carregar()

    def _salvar_unlocked(self) -> None:
        """Grava o estado de forma atomica via arquivo temporario."""
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.caminho.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._dados, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.caminho)

    def _carregar(self) -> dict[str, Any]:
        """Carrega o estado do disco ou inicializa vazio se ausente."""
        base = _estado_inicial()
        if not self.caminho.exists():
            return base
        try:
            with open(self.caminho, "r", encoding="utf-8") as fh:
                lido = json.load(fh)
            if isinstance(lido, dict):
                base.update(lido)
        except (OSError, json.JSONDecodeError):
            pass
        return base

    def limpar(self) -> None:
        """Remove o arquivo de estado e zera os dados em memoria."""
        with self._lock:
            self._dados = _estado_inicial()
            if self.caminho.exists():
                self.caminho.unlink()

    def obter_erp(self, numero: str) -> dict[str, Any] | None:
        """Retorna o registro de lancamento ERP salvo para o numero."""
        with self._lock:
            reg = self._dados["erp_lancados"].get(numero)
            return dict(reg) if reg else None

    def registrar_erp(self, numero: str, id_erp: str) -> None:
        """Salva um lancamento ERP concluido no estado."""
        with self._lock:
            self._dados["erp_lancados"][numero] = {"id_erp": id_erp}
            self._salvar_unlocked()

    def obter_portal(self, numero: str) -> dict[str, Any] | None:
        """Retorna o registro de aprovacao no portal salvo para o numero."""
        with self._lock:
            reg = self._dados["portal_aprovacoes"].get(numero)
            return dict(reg) if reg else None

    def registrar_portal(self, numero: str, centro_custo: str, protocolo: str) -> None:
        """Salva uma aprovacao de fatura no portal no estado."""
        with self._lock:
            self._dados["portal_aprovacoes"][numero] = {
                "centro_custo": centro_custo,
                "protocolo": protocolo,
            }
            self._salvar_unlocked()

    def desktop_ja_lancado(self, id_pagamento: str) -> bool:
        """Indica se um pagamento ja foi lancado no ERP desktop."""
        with self._lock:
            return id_pagamento in self._dados["desktop_lancados"]

    def registrar_desktop(self, id_pagamento: str) -> None:
        """Salva um pagamento lancado no ERP desktop no estado."""
        with self._lock:
            if id_pagamento not in self._dados["desktop_lancados"]:
                self._dados["desktop_lancados"].append(id_pagamento)
                self._salvar_unlocked()
