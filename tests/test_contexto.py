"""DETER (amostra real do WFS de 29/11/2026) e flags de contexto por hexágono."""
import gzip
import json

import h3
from conftest import FIXTURES

from ingestao import deter
from ingestao.contexto import Contexto

GRUPOS = {"desmatamento": ["DESMATAMENTO_CR", "DESMATAMENTO_VEG", "MINERACAO"],
          "degradacao": ["DEGRADACAO", "CS_DESORDENADO", "CS_GEOMETRICO"],
          "queimada": ["CICATRIZ_DE_QUEIMADA"]}


def feicoes():
    return json.loads((FIXTURES / "deter_amostra.json").read_text(encoding="utf-8"))["features"]


def test_deter_grupos_celulas_e_pontos():
    fs = feicoes()
    r = deter.processar(fs, GRUPOS)
    esperado = {g: sum(f["properties"]["classname"] in cl for f in fs) for g, cl in GRUPOS.items()}
    assert r["por_grupo"] == esperado and sum(esperado.values()) == len(fs)
    assert len(r["pontos"]) == len(fs)
    assert all(-18.5 < p[0] < 5.5 and -74.5 < p[1] < -43.5 for p in r["pontos"])
    assert r["ultimo_alerta"] == max(f["properties"]["view_date"] for f in fs)
    for c, gs in r["celulas"].items():
        assert h3.get_resolution(c) == 6
        assert set(gs) <= set(GRUPOS) and all(e["area_km2"] >= 0 for e in gs.values())


def test_deter_classe_fora_dos_grupos_e_ignorada():
    r = deter.processar(feicoes(), {"desmatamento": ["DESMATAMENTO_CR"]})
    assert set(r["por_grupo"]) == {"desmatamento"}
    assert all(set(g) == {"desmatamento"} for g in r["celulas"].values())


def montar_contexto(tmp_path, com_ti=True):
    a, b, fora = (h3.latlng_to_cell(-3.1, -60.0, 6), h3.latlng_to_cell(-3.1, -60.1, 6),
                  h3.latlng_to_cell(-15.8, -47.9, 6))
    dados, pub = tmp_path / "dados", tmp_path / "pub"
    dados.mkdir()
    pub.mkdir()
    cel = {"res": 6, "raio_km": 10, "h3": [a, b], "municipio": [0, 1],
           "ti_dentro": [0, -1], "ti_perto": [0, 0], "uc_dentro": [-1, -1], "uc_perto": [-1, 0]}
    with gzip.open(dados / "celulas_res6.json.gz", "wt", encoding="utf-8") as f:
        json.dump(cel, f)
    (pub / "municipios.json").write_text(json.dumps([{"codigo": "1302603", "nome": "Manaus", "uf": "AM"},
                                                     {"codigo": "1302900", "nome": "Iranduba", "uf": "AM"}]), encoding="utf-8")
    (dados / "ucs.json").write_text(json.dumps([{"nome": "APA X"}]), encoding="utf-8")
    if com_ti:
        (dados / "tis.json").write_text(json.dumps([{"nome": "TI Y"}]), encoding="utf-8")
    return Contexto(dados, pub), a, b, fora


def test_flags_res6(tmp_path):
    ctx, a, b, fora = montar_contexto(tmp_path)
    ctx.usar_deter({"celulas": {a: {"desmatamento": {"ultimo": "2026-11-20", "area_km2": 0.5}}}})
    x = ctx.res6(a)
    assert (x["municipio_nome"], x["uf"]) == ("Manaus", "AM")
    assert x["ti"] == {"situacao": "dentro", "nome": "TI Y"} and x["uc"] is None
    assert x["deter"]["desmatamento"]["ultimo"] == "2026-11-20"
    y = ctx.res6(b)
    assert y["ti"]["situacao"] == "perto" and y["uc"] == {"situacao": "perto", "nome": "APA X"} and y["deter"] is None
    assert ctx.res6(fora) is None and not ctx.na_amazonia_legal(fora)


def test_sem_arquivo_de_ti_fica_indisponivel_e_nao_falso(tmp_path):
    ctx, a, _, _ = montar_contexto(tmp_path, com_ti=False)
    assert not ctx.ti_disponivel and ctx.res6(a)["ti"] is None


def test_res5_agrega_filhos(tmp_path):
    ctx, a, b, _ = montar_contexto(tmp_path)
    ctx.usar_deter(None)
    x = ctx.res5(h3.cell_to_parent(a, 5), {a: 1, b: 5})
    assert x["municipio_nome"] == "Iranduba"  # filho com mais focos
    assert x["ti"]["situacao"] == "dentro" and x["uc"]["situacao"] == "perto"
