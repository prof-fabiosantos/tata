"""Deduplicação espaço-temporal entre satélites."""
from ingestao.dedup import agrupar, distancia_km, resumo
from ingestao.esquema import foco


def f(sat, hora, lat, lon, fonte="firms", sensor="VIIRS"):
    if sat.startswith("Sentinel"):
        fonte, sensor = "sentinel3", "SLSTR"
    return foco(fonte, sat, sensor, f"2026-11-28T{hora}:00Z", lat, lon, 10.0, "nominal", "dia")


def test_distancia():
    assert abs(distancia_km(0, 0, 0, 1) - 111.2) < 0.2


def test_mesmo_fogo_em_dois_satelites_vira_um_foco():
    g = agrupar([f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-21", "17:58", -8.004, -55.003)])
    assert g[0]["grupo"] == g[1]["grupo"]
    assert resumo(g) == {"deteccoes": 2, "focos_unicos": 1, "deteccoes_por_fonte": {"firms": 2}}


def test_pixels_vizinhos_da_mesma_passagem_continuam_distintos():
    g = agrupar([f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-20", "17:10", -8.0, -55.0035)])
    assert g[0]["grupo"] != g[1]["grupo"]


def test_longe_ou_tarde_demais_nao_junta():
    longe = agrupar([f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-21", "17:20", -8.0, -55.02)])  # ~2,2 km
    tarde = agrupar([f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-21", "18:30", -8.0, -55.0)])  # 80 min
    assert len({x["grupo"] for x in longe}) == 2 and len({x["grupo"] for x in tarde}) == 2


def test_criterio_configuravel():
    par = [f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-21", "17:20", -8.0, -55.02)]
    assert len({x["grupo"] for x in agrupar(par, distancia_km_max=3)}) == 1
    tarde = [f("NOAA-20", "17:10", -8.0, -55.0), f("NOAA-21", "18:30", -8.0, -55.0)]
    assert len({x["grupo"] for x in agrupar(tarde, intervalo_min=90)}) == 1


def test_um_a_um_por_satelite_frente_de_fogo():
    # Frente com 3 pixels do NOAA-20 e 3 do NOAA-21 50 min depois: 3 focos únicos, não 1.
    n20 = [f("NOAA-20", "17:10", -8.0, -55.0 - 0.0035 * k) for k in range(3)]
    n21 = [f("NOAA-21", "18:00", -8.0005, -55.0 - 0.0035 * k) for k in range(3)]
    g = agrupar(n20 + n21)
    assert resumo(g)["focos_unicos"] == 3
    assert all(len([x for x in g if x["grupo"] == gr]) == 2 for gr in {x["grupo"] for x in g})


def test_sentinel3_e_viirs_juntam_e_fonte_e_preservada():
    g = agrupar([f("Sentinel-3A", "01:40", -8.0, -55.0), f("NOAA-20", "02:05", -8.003, -55.0)])
    assert len({x["grupo"] for x in g}) == 1
    assert {x["fonte"] for x in g} == {"sentinel3", "firms"}


def test_nao_altera_entrada():
    entrada = [f("NOAA-20", "17:10", -8.0, -55.0)]
    agrupar(entrada)
    assert "grupo" not in entrada[0]
