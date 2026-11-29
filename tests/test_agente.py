"""Agente: ferramenta escolhida, conferência de números, lugares no texto e respostas fixas.
Usa um conjunto de dados mínimo montado aqui (os dados reais mudam a cada ingestão)."""
import json
import os
import sys

import h3
import pytest
from conftest import RAIZ

sys.path.insert(0, str(RAIZ / "api"))
os.environ["JEV_MOCK"] = "1"
os.environ["GEMINI_MOCK"] = "1"
from _agente import dados, decisao  # noqa: E402

CEL = h3.latlng_to_cell(-7.26, -64.80, 6)  # Lábrea (AM)


@pytest.fixture(autouse=True)
def dados_minimos(tmp_path, monkeypatch):
    d = tmp_path
    (d / "contexto").mkdir()
    (d / "historico").mkdir()
    mun = [{"codigo": "1302405", "nome": "Lábrea", "uf": "AM"}, {"codigo": "1500602", "nome": "Altamira", "uf": "PA"}]
    faixas = [{"id": "baixa", "nome": "Baixa", "min": 0}, {"id": "moderada", "nome": "Moderada", "min": 1},
              {"id": "alta", "nome": "Alta", "min": 3}, {"id": "critica", "nome": "Crítica", "min": 4}]
    estado = {"gerado_utc": "2026-11-29T18:00:00Z", "satelites_que_contribuiram": ["NOAA-20"],
              "fontes": {"sentinel3": {"status": "falha", "erro": "x"},
                         "firms": {"status": "ok", "satelites": ["NOAA-20"], "ultima_passagem_utc": "2026-11-29T17:40:00Z"}},
              "deter": {"status": "ok", "ultimo_alerta": "2026-11-20"}, "contexto": {"ti_disponivel": True, "raio_km": 10},
              "tendencia": {"base_suficiente": False, "dias_de_historico": 3, "recentes": 12, "anteriores": 0},
              "parametros": {"risco": {"faixas": faixas}}}
    hexs = {"h3": [CEL], "focos": [12], "deteccoes": [15], "frp_soma": [80.5], "frp_max": [33.2], "sat": [8],
            "ultimo": [29408980], "mun": [0], "ti": [1], "ti_nome": ["TI Exemplo"], "uc": [0], "uc_nome": [None],
            "deter": [1], "deter_ultimo": ["2026-11-20"], "tend": [None], "perfil": ["p2110"], "faixa": [3], "jev": ["confirmada"]}
    rank = {"municipios": [{"codigo": "1302405", "nome": "Lábrea", "uf": "AM", "focos": 12, "deteccoes": 15, "frp_soma": 80.5,
                            "hexagonos": 1, "por_faixa": {"baixa": 0, "moderada": 0, "alta": 0, "critica": 1}, "ultimo": 29408980}]}
    arquivos = {"estado.json": estado, "contexto/municipios.json": mun,
                "historico/municipios_diario.json": [{"dia": "2026-11-29", "municipio": "1302405", "focos": 12, "deteccoes": 15}]}
    for j in ("24h", "7d", "30d"):
        arquivos[f"hex_{j}_r6.json"] = hexs
        arquivos[f"municipios_{j}.json"] = rank
    for nome, obj in arquivos.items():
        (d / nome).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(dados, "DADOS", d)


def ferramenta(r):
    return next(t["ferramenta"] for t in r["trilha"] if "ferramenta" in t)


def test_focos_no_municipio_cita_fonte_e_passagem():
    r = decisao.responder("Quantos focos em Lábrea hoje?")
    assert ferramenta(r) == "focos_por_municipio(Lábrea, 24h)"
    assert "12 focos" in r["resposta"] and "NOAA-20" in r["resposta"] and "29/11 às 13h40" in r["resposta"]
    assert "Sentinel-3: indisponível" in r["resposta"]
    assert r["locais"] and r["locais"][0]["hexagono"] == CEL
    assert r["locais"][0]["rotulo"] == "Ver no mapa: Lábrea (AM) · 12 focos · crítica"
    assert len({l["hexagono"] for l in r["locais"]}) == len(r["locais"])  # sem áreas repetidas


def test_area_selecionada_e_flags():
    r = decisao.responder("Por que esta área está crítica?", {"hexagono": CEL})
    assert ferramenta(r).startswith("area(")
    a = r["fatos"]["area"]
    assert a["faixa_de_atencao"] == "Crítica" and "desmatamento" in a["deter_90_dias"] and a["terra_indigena"].startswith("a até 10 km")


def test_perto_de_coordenadas():
    r = decisao.responder("Tem foco perto de -7,30, -64,85?")
    assert ferramenta(r).startswith("focos_perto_de(-7.30, -64.85")
    assert r["fatos"]["focos_perto"]["focos"] == "12"


def test_tendencia_sem_base_avisa():
    r = decisao.responder("Os focos estão aumentando em Lábrea?")
    assert "14 dias" in r["fatos"]["tendencia"]["observacao"]


def test_areas_criticas_por_estado():
    r = decisao.responder("Onde está pior no Amazonas?")
    assert ferramenta(r) == "hexagonos_criticos(24h, AM)"


def test_fora_do_tema_resposta_fixa():
    r = decisao.responder("Qual a cotação do dólar?")
    assert r["fonte_texto"] == "fixo"


def test_conferencia_barra_numero_inventado():
    fatos = {"municipios": [{"focos": "12", "ultimo_foco": "29/11 às 13h40"}]}
    assert decisao.numeros_nao_verificados("Lábrea teve 12 focos, o último em 29/11 às 13h40.", fatos) == []
    assert decisao.numeros_nao_verificados("Lábrea teve 77 focos.", fatos) == ["77"]  # presença, não posição (limite conhecido)


def test_gemini_com_numero_sem_fonte_vira_template(monkeypatch):
    monkeypatch.setattr(decisao.gemini, "ativo", lambda: True)
    monkeypatch.setattr(decisao.gemini, "redigir", lambda *a, **k: "Lábrea teve 999 focos de calor.")
    r = decisao.responder("Quantos focos em Lábrea hoje?")
    assert r["fonte_texto"] == "template" and "999" not in r["resposta"]
    assert any(t.get("numeros_sem_fonte") == ["999"] for t in r["trilha"])


def test_lugares_no_texto():
    assert [m["nome"] for m in dados.achar_municipios("e em Altamira, PA?")] == ["Altamira"]
    assert dados.achar_uf("focos para hoje") is None and dados.achar_uf("no Pará") == "PA"
    assert dados.achar_coordenadas("-3,1 -60,02") == (-3.1, -60.02)
