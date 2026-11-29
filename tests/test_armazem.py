"""Armazém de detecções brutas: o NT substitui o NR; fonte que falhou não apaga dados."""
import datetime as dt

from ingestao import armazem
from ingestao.esquema import foco


def d(sat, quando, lat, origem, fonte="firms", sensor="VIIRS"):
    if sat.startswith("Sentinel"):
        fonte, sensor = "sentinel3", "SLSTR"
    return {**foco(fonte, sat, sensor, quando, lat, -55.0, 4.0, "nominal", "noite"), "origem": origem}


def test_mesclar_substitui_so_origens_renovadas(tmp_path):
    s3_nr = d("Sentinel-3A", "2026-11-28T01:40:00Z", -8.0, "S3:A:1")
    viirs = d("NOAA-20", "2026-11-28T05:10:00Z", -9.0, "FIRMS:VIIRS_NOAA20_NRT:2026-11-28")
    assert armazem.mesclar(tmp_path, [s3_nr, viirs], {"S3:A:1", "FIRMS:VIIRS_NOAA20_NRT:2026-11-28"}) == ["2026-11-28"]
    # NT do mesmo trecho, com posição levemente diferente; o FIRMS falhou nesta execução
    s3_nt = d("Sentinel-3A", "2026-11-28T01:40:00Z", -8.0004, "S3:A:1")
    armazem.mesclar(tmp_path, [s3_nt], {"S3:A:1"})
    linhas = armazem.ler_dia(tmp_path, "2026-11-28")
    assert sorted(r["id"] for r in linhas) == sorted([s3_nt["id"], viirs["id"]])
    assert isinstance(linhas[0]["lat"], float)


def test_origem_renovada_vazia_remove_deteccoes_antigas(tmp_path):
    v = d("NOAA-20", "2026-11-28T05:10:00Z", -9.0, "FIRMS:VIIRS_NOAA20_NRT:2026-11-28")
    armazem.mesclar(tmp_path, [v], {v["origem"]})
    assert armazem.mesclar(tmp_path, [], {v["origem"]}) == ["2026-11-28"]
    assert armazem.ler_dia(tmp_path, "2026-11-28") == []


def test_sem_mudanca_nao_regrava(tmp_path):
    v = d("NOAA-20", "2026-11-28T05:10:00Z", -9.0, "FIRMS:X:2026-11-28")
    armazem.mesclar(tmp_path, [v], {v["origem"]})
    assert armazem.mesclar(tmp_path, [v], {v["origem"]}) == []


def test_podar(tmp_path):
    for dia in ("2026-11-20", "2026-11-26", "2026-11-28"):
        armazem.gravar_dia(tmp_path, dia, [])
    assert armazem.podar(tmp_path, 3, dt.date(2026, 11, 28)) == ["2026-11-20"]
    assert armazem.dias_guardados(tmp_path) == ["2026-11-26", "2026-11-28"]
