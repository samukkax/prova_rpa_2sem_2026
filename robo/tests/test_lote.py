"""Testes unitarios de validacao, normalizacao e regras de lotes."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

ROBO_DIR = Path(__file__).resolve().parent.parent
if str(ROBO_DIR) not in sys.path:
    sys.path.insert(0, str(ROBO_DIR))

from config.settings import converter_bool  # noqa: E402
from modules.logger import mascarar_email  # noqa: E402
from modules.lote import (  # noqa: E402
    formatar_cnpj, ler_e_processar_arquivo_lote, normalizar_data,
    normalizar_valor, processar_linhas_lote, validar_cnpj,
)


class TestValidacaoENormalizacao:
    @pytest.mark.parametrize("cnpj", ["11.222.333/0001-81", "22333444000181", "55666777000181"])
    def test_cnpjs_validos(self, cnpj: str) -> None:
        assert validar_cnpj(cnpj) is True

    @pytest.mark.parametrize("cnpj", ["11.222.333/0001-00", "12.345.678/0001", "00000000000000", ""])
    def test_cnpjs_invalidos(self, cnpj: str) -> None:
        assert validar_cnpj(cnpj) is False

    def test_formatar_e_normalizar(self) -> None:
        assert formatar_cnpj("22333444000181") == "22.333.444/0001-81"
        assert normalizar_valor("R$ 12.500,00") == 12500.00
        assert normalizar_valor("450,9") == 450.90
        assert normalizar_valor("") is None
        assert normalizar_data("2026-12-06") == "06/12/2026"
        assert normalizar_data("31/02/2026") is None


class TestRegrasLote:
    def test_decisao_status_completa(self) -> None:
        cats = {"55666777000181": "Marketing", "88999000000198": "Marketing"}
        linhas = [
            {"id_pagamento": "P1", "cnpj_fornecedor": "11222333000181", "valor": "1.250,00", "vencimento": "2026-12-01"},
            {"id_pagamento": "P2", "cnpj_fornecedor": "11.222.333/0001-00", "valor": "300,00", "vencimento": "02/12/2026"},
            {"id_pagamento": "P3", "cnpj_fornecedor": "11.222.333/0001-81", "valor": "10.000,01", "vencimento": "03/12/2026"},
            {"id_pagamento": "P4", "cnpj_fornecedor": "55666777000181", "valor": "6.000,00", "vencimento": "04/12/2026"},
            {"id_pagamento": "P5", "cnpj_fornecedor": "22.333.444/0001-81", "valor": "7.500,00", "vencimento": "05/12/2026"},
            {"id_pagamento": "P6", "cnpj_fornecedor": "11.222.333/0001-81", "valor": "-10,00", "vencimento": "06/12/2026"},
            {"id_pagamento": "P7", "cnpj_fornecedor": "11.222.333/0001-81", "valor": "100,00", "vencimento": "07/12/2026"},
        ]
        res = processar_linhas_lote("lote_x", linhas, cats, 10000.00, 5000.00)
        assert {r["id_pagamento"]: r["status"] for r in res} == {
            "P1": "APROVADO", "P2": "REJEITADO_CADASTRO", "P3": "AUDITORIA",
            "P4": "AUDITORIA", "P5": "APROVADO", "P6": "ERRO_CRITICO", "P7": "NAO_PROCESSADO",
        }

    def test_limite_dinamico_e_arquivo_ausente(self, tmp_path: Path) -> None:
        lin = [{"id_pagamento": "P8", "cnpj_fornecedor": "11.222.333/0001-81", "valor": "4.000,00",
                "vencimento": "01/12/2026"}]
        assert processar_linhas_lote("l", lin, {}, 5000.0, 5000.0)[0]["status"] == "APROVADO"
        assert processar_linhas_lote("l", lin, {}, 3000.0, 5000.0)[0]["status"] == "AUDITORIA"
        assert ler_e_processar_arquivo_lote(tmp_path / "x.csv", {}, 1e4, 5e3, logging.getLogger("t")) == []

    def test_config_bool_e_mascara_email(self) -> None:
        assert converter_bool("false", True) is False
        assert converter_bool("true", False) is True
        with pytest.raises(ValueError):
            converter_bool("invalido", False)
        assert mascarar_email("faturamento@alfatec.com.br") == "f***@alfatec.com.br"
