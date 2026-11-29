"""Parser do FRP_in.nc (Sentinel-3 SLSTR Level-2 FRP) → focos no esquema único.

Variáveis conferidas em arquivos reais em 29/11/2026 (NT, baseline FRP_NTC.005, diurnos e noturnos):
    dimensão "fires"; latitude, longitude (graus); time (microssegundos desde 2000-01-01T00:00:00Z);
    FRP_MWIR (MW, canais S7/F1); Day_night (1 = dia, ângulo solar zenital < 85°);
    classification (bits: 1 vegetation_fire, 2 onshore_gas_flare, 4 offshore_gas_flare,
    8 volcanic, 16 industrial).
Não há variável de confiança (fica None) nem FRP SWIR nesses arquivos. Pontos classificados como
queima de gás, vulcão ou indústria são descartados: o Tatá trata de fogo na paisagem.
"""
import datetime as dt

import numpy as np

from .esquema import foco, no_bbox

EPOCA = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
NAO_VEGETACAO = 2 | 4 | 8 | 16  # gás em terra, gás no mar, vulcânico, industrial
OBRIGATORIAS = ("latitude", "longitude", "time", "Day_night", "classification")


class ErroFRP(RuntimeError):
    pass


def _array(v):
    a = np.ma.masked_invalid(np.ma.asarray(v[:], dtype="float64"))
    return a


def ler(caminho, satelite: str, bbox=None) -> list[dict]:
    import netCDF4

    with netCDF4.Dataset(caminho) as d:
        faltam = [n for n in OBRIGATORIAS if n not in d.variables]
        if faltam:
            raise ErroFRP(f"variáveis ausentes no FRP_in.nc: {faltam}")
        if "fires" not in d.dimensions or len(d.dimensions["fires"]) == 0:
            return []
        lat, lon, tempo = _array(d.variables["latitude"]), _array(d.variables["longitude"]), _array(d.variables["time"])
        dia = np.ma.asarray(d.variables["Day_night"][:])
        classe = np.ma.asarray(d.variables["classification"][:]).astype("int64")
        frp = _array(d.variables["FRP_MWIR"]) if "FRP_MWIR" in d.variables else None
        focos = []
        for k in range(lat.shape[0]):
            if np.ma.is_masked(lat[k]) or np.ma.is_masked(lon[k]) or np.ma.is_masked(tempo[k]):
                continue
            if int(classe[k]) & NAO_VEGETACAO:
                continue
            la, lo = float(lat[k]), float(lon[k])
            if bbox and not no_bbox(la, lo, bbox):
                continue
            quando = (EPOCA + dt.timedelta(microseconds=int(tempo[k]))).strftime("%Y-%m-%dT%H:%M:%SZ")
            valor = None if frp is None or np.ma.is_masked(frp[k]) else float(frp[k])
            focos.append(foco("sentinel3", satelite, "SLSTR", quando, la, lo,
                              valor if valor is None or valor >= 0 else None, None,
                              "dia" if int(dia[k]) == 1 else "noite"))
        return focos
