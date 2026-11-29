"""Regra das faixas de atenção e conferência da escolha do Jev."""
import json

import pytest

from ingestao import risco
from ingestao.comum import config

R = config()["risco"]


@pytest.mark.parametrize("focos,frp,janela,esperado", [
    (1, 5.0, "24h", 0), (3, 5.0, "24h", 1), (10, 5.0, "24h", 2), (1, 30.0, "24h", 1), (1, 150.0, "24h", 2),
    (9, None, "7d", 0), (10, None, "7d", 1), (80, None, "30d", 2)])
def test_intensidade(focos, frp, janela, esperado):
    assert risco.intensidade(focos, frp, janela, R) == esperado


@pytest.mark.parametrize("p,faixa", [
    ((0, False, False, False), "baixa"), ((0, False, True, False), "moderada"), ((2, False, False, False), "moderada"),
    ((0, True, False, False), "moderada"), ((1, True, False, False), "alta"), ((1, True, True, False), "critica"),
    ((2, True, False, False), "critica"), ((2, True, True, True), "critica")])
def test_faixa_pela_regra(p, faixa):
    assert risco.faixa_pela_regra(p, R) == faixa


def test_tendencia_sem_base_nao_conta():
    assert risco.tendencia_alta(50, 0, False, R) is None
    assert risco.tendencia_alta(10, 5, True, R) is True
    assert risco.tendencia_alta(4, 0, True, R) is False  # menos que o mínimo de focos
    assert risco.tendencia_alta(9, 5, True, R) is False


def test_perguntas_cobrem_todas_as_faixas():
    q = risco.perguntas(risco.todos_perfis(), R)
    assert len(q) == 24
    assert set(next(iter(q.values()))["criteria"]) == {"baixa", "moderada", "alta", "critica"}


def test_jev_divergente_e_corrigido(monkeypatch, tmp_path):
    def falso(state, questions):
        return {"answers": {k: {"type": "choice", "choice": "baixa", "confidence": 0.7} for k in questions},
                "model": "jev-teste", "simulado": False}
    monkeypatch.setattr(risco.jev, "perguntar", falso)
    out = risco.classificar_perfis([(0, False, False, False), (2, True, True, False)], R, tmp_path / "c.json")
    assert out["p0000"]["status"] == "confirmada"
    assert out["p2110"] == {"faixa": "critica", "faixa_jev": "baixa", "status": "corrigida", "confianca": 0.7, "modelo": "jev-teste"}
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["perfis"]["p2110"]["faixa"] == "critica"


def test_jev_fora_do_ar_vale_a_regra(monkeypatch):
    def quebra(state, questions):
        raise RuntimeError("Jev respondeu 503")
    monkeypatch.setattr(risco.jev, "perguntar", quebra)
    out = risco.classificar_perfis([(1, True, False, False)], R)
    assert out["p1100"]["faixa"] == "alta" and out["p1100"]["status"] == "regra"


def test_cache_reaproveita(monkeypatch, tmp_path):
    chamadas = []

    def falso(state, questions):
        chamadas.append(1)
        return {"answers": {k: {"choice": "moderada"} for k in questions}, "model": "m", "simulado": False}
    monkeypatch.setattr(risco.jev, "perguntar", falso)
    risco.classificar_perfis([(2, False, False, False)], R, tmp_path / "c.json")
    risco.classificar_perfis([(2, False, False, False)], R, tmp_path / "c.json")
    assert len(chamadas) == 1
