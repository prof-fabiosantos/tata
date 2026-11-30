"""Parser do FRP_in.nc com amostras reais do Sentinel-3B (NT, baseline 005): uma passagem diurna
(26/11/2026, Rondônia, 20 focos) e uma noturna (28/11/2026, fora da Amazônia Legal, 9 focos)."""
import shutil

import netCDF4
import pytest
from conftest import BBOX, FIXTURES

from ingestao import frp_s3
from ingestao.esquema import CAMPOS

DIA = FIXTURES / "frp_in_s3b_dia_amostra.nc"
NOITE = FIXTURES / "frp_in_s3b_noite_amostra.nc"


def test_passagem_diurna_no_esquema_unico():
    focos = frp_s3.ler(DIA, "Sentinel-3B", BBOX)
    assert len(focos) == 20
    f = focos[0]
    assert tuple(f) == CAMPOS
    assert (f["fonte"], f["satelite"], f["sensor"], f["confianca"]) == ("sentinel3", "Sentinel-3B", "SLSTR", None)
    assert all(x["dia_noite"] == "dia" for x in focos)
    assert all(x["datahora_utc"].startswith("2026-11-26T13:5") for x in focos)  # passagem das 13h52–13h55 UTC
    assert all(5 < x["frp_mw"] < 140 for x in focos)
    assert all(-13.0 < x["lat"] < -12.9 and -62.7 < x["lon"] < -62.6 for x in focos)


def test_passagem_noturna_e_recorte():
    todos = frp_s3.ler(NOITE, "Sentinel-3B")
    assert len(todos) == 9 and all(x["dia_noite"] == "noite" for x in todos)
    assert todos[0]["datahora_utc"].startswith("2026-11-28T03:3")
    assert frp_s3.ler(NOITE, "Sentinel-3B", BBOX) == []  # lon -75: fora da Amazônia Legal


def test_queima_de_gas_e_descartada(tmp_path):
    copia = tmp_path / "frp.nc"
    shutil.copy(DIA, copia)
    with netCDF4.Dataset(copia, "a") as d:
        c = d.variables["classification"][:]
        c[0], c[1] = 2, 16  # gás em terra, industrial
        d.variables["classification"][:] = c
    assert len(frp_s3.ler(copia, "Sentinel-3B", BBOX)) == 18


def test_frp_ausente_vira_none(tmp_path):
    copia = tmp_path / "frp.nc"
    with netCDF4.Dataset(DIA) as a, netCDF4.Dataset(copia, "w") as b:
        b.createDimension("fires", len(a.dimensions["fires"]))
        for n in frp_s3.OBRIGATORIAS:
            v = a.variables[n]
            b.createVariable(n, v.dtype, ("fires",))[:] = v[:]
    focos = frp_s3.ler(copia, "Sentinel-3B", BBOX)
    assert len(focos) == 20 and all(f["frp_mw"] is None for f in focos)


def test_variavel_obrigatoria_ausente_e_erro(tmp_path):
    copia = tmp_path / "frp.nc"
    with netCDF4.Dataset(copia, "w") as b:
        b.createDimension("fires", 1)
        b.createVariable("latitude", "f8", ("fires",))[:] = [-3.0]
    with pytest.raises(frp_s3.ErroFRP):
        frp_s3.ler(copia, "Sentinel-3B")


NR = FIXTURES / "frp_nr_s3b_mwir_standard_amostra.nc"


def test_formato_nr_mwir_standard():
    """NR (EUMETSAT, baseline 003): FRP_MWIR1km_standard.nc, com confiança por classe e solar_zenith."""
    focos = frp_s3.ler(NR, "Sentinel-3B", BBOX)
    assert len(focos) == 8
    assert all(tuple(f) == CAMPOS and f["fonte"] == "sentinel3" for f in focos)
    assert [f["confianca"] for f in focos].count("alta") == 4
    assert {f["confianca"] for f in focos} == {"baixa", "nominal", "alta"}
    assert all(f["dia_noite"] == "dia" for f in focos)  # passagem das 13h45 UTC, zênite solar ~26–31°
    assert all(f["datahora_utc"].startswith("2026-11-30T13:4") for f in focos)
    assert max(f["frp_mw"] for f in focos) == 71.39


def test_formato_nr_painel_solar_descartado(tmp_path):
    copia = tmp_path / "nr.nc"
    shutil.copy(NR, copia)
    with netCDF4.Dataset(copia, "a") as d:
        c = d.variables["classification"][:]
        c[0] = 32  # painel solar
        d.variables["classification"][:] = c
    assert len(frp_s3.ler(copia, "Sentinel-3B", BBOX)) == 7


def test_formato_desconhecido_e_erro(tmp_path):
    copia = tmp_path / "x.nc"
    with netCDF4.Dataset(copia, "w") as b:
        b.createDimension("outra", 1)
    with pytest.raises(frp_s3.ErroFRP):
        frp_s3.ler(copia, "Sentinel-3B")
