"""Parser do arquivo de medição do FRP (Sentinel-3 SLSTR Level-2) → focos no esquema único.

Há dois formatos, conferidos em arquivos reais (o formato é reconhecido pela dimensão):

NT, baseline FRP_NTC.005 (ESA), arquivo FRP_in.nc, dimensão "fires" (29/11/2026):
    latitude, longitude; time (µs desde 2000-01-01T00:00:00Z); FRP_MWIR (MW);
    Day_night (1 = dia, ângulo solar zenital < 85°); classification. Sem variável de confiança.

NR, baseline FRP_NRT.003 (EUMETSAT, IPF 04.05), arquivo FRP_MWIR1km_standard.nc,
dimensão "fires_MWIR1km_standard" (30/11/2026):
    latitude, longitude; time (µs desde 2000); FRP_MWIR (MW, "FRP de referência");
    solar_zenith (graus; dia se < 85°, a mesma regra do Day_night do NT);
    confidence_class_MWIR (0 baixa, 1 nominal, 2 alta); classification.

classification (bits): 1 vegetation_fire, 2 onshore_gas_flare, 4 offshore_gas_flare, 8 volcanic,
16 industrial, 32 solar_panel (só no NR). Pontos que não são fogo na paisagem são descartados.
"""
import datetime as dt

import numpy as np

from .esquema import foco, no_bbox

EPOCA = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
NAO_VEGETACAO = 2 | 4 | 8 | 16 | 32  # gás em terra, gás no mar, vulcânico, industrial, painel solar
ZENITE_DIA = 85.0
CONFIANCA_CLASSE = {0: "baixa", 1: "nominal", 2: "alta"}
FORMATOS = {
    "fires": {"obrigatorias": ("latitude", "longitude", "time", "Day_night", "classification")},
    "fires_MWIR1km_standard": {"obrigatorias": ("latitude", "longitude", "time", "solar_zenith", "classification")},
}
OBRIGATORIAS = FORMATOS["fires"]["obrigatorias"]  # formato NT (usado nos testes)


class ErroFRP(RuntimeError):
    pass


def _array(v):
    return np.ma.masked_invalid(np.ma.asarray(v[:], dtype="float64"))


def ler(caminho, satelite: str, bbox=None) -> list[dict]:
    import netCDF4

    with netCDF4.Dataset(caminho) as d:
        dim = next((n for n in FORMATOS if n in d.dimensions), None)
        if dim is None:
            raise ErroFRP(f"formato de FRP desconhecido (dimensões {list(d.dimensions)})")
        faltam = [n for n in FORMATOS[dim]["obrigatorias"] if n not in d.variables]
        if faltam:
            raise ErroFRP(f"variáveis ausentes no arquivo de FRP: {faltam}")
        if len(d.dimensions[dim]) == 0:
            return []
        v = d.variables
        lat, lon, tempo = _array(v["latitude"]), _array(v["longitude"]), _array(v["time"])
        classe = np.ma.asarray(v["classification"][:]).astype("int64")
        frp = _array(v["FRP_MWIR"]) if "FRP_MWIR" in v else None
        if dim == "fires":
            dia = np.ma.asarray(v["Day_night"][:]) == 1
            conf = None
        else:
            zen = _array(v["solar_zenith"])
            dia = np.ma.filled(zen < ZENITE_DIA, False)
            conf = np.ma.asarray(v["confidence_class_MWIR"][:]) if "confidence_class_MWIR" in v else None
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
            confianca = None if conf is None or np.ma.is_masked(conf[k]) else CONFIANCA_CLASSE.get(int(conf[k]))
            focos.append(foco("sentinel3", satelite, "SLSTR", quando, la, lo,
                              valor if valor is None or valor >= 0 else None, confianca,
                              "dia" if bool(dia[k]) else "noite"))
        return focos
