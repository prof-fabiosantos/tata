"""Esquema único de foco, igual para Sentinel-3 e VIIRS.

    id, fonte, satelite, sensor, datahora_utc, lat, lon, frp_mw, confianca, dia_noite

- fonte: "sentinel3" ou "firms"
- satelite: "Sentinel-3A", "Sentinel-3B", "S-NPP", "NOAA-20", "NOAA-21"
- sensor: "SLSTR" ou "VIIRS"
- datahora_utc: "AAAA-MM-DDTHH:MM:SSZ"
- frp_mw: potência radiativa do fogo em MW (None quando a fonte não informa)
- confianca: "baixa", "nominal" ou "alta" (None quando a fonte não informa)
- dia_noite: "dia" ou "noite"
"""
import hashlib

CAMPOS = ("id", "fonte", "satelite", "sensor", "datahora_utc", "lat", "lon", "frp_mw", "confianca", "dia_noite")
FONTES = {"sentinel3", "firms"}
SATELITES = {"Sentinel-3A", "Sentinel-3B", "S-NPP", "NOAA-20", "NOAA-21"}
CONFIANCAS = {"baixa", "nominal", "alta", None}
DIA_NOITE = {"dia", "noite"}


def gerar_id(fonte, satelite, datahora_utc, lat, lon) -> str:
    """Estável entre execuções: a mesma detecção recebe o mesmo id."""
    base = f"{fonte}|{satelite}|{datahora_utc}|{lat:.5f}|{lon:.5f}"
    return hashlib.sha1(base.encode()).hexdigest()[:16]


def foco(fonte, satelite, sensor, datahora_utc, lat, lon, frp_mw, confianca, dia_noite) -> dict:
    lat, lon = round(float(lat), 5), round(float(lon), 5)
    f = {"id": gerar_id(fonte, satelite, datahora_utc, lat, lon), "fonte": fonte, "satelite": satelite,
         "sensor": sensor, "datahora_utc": datahora_utc, "lat": lat, "lon": lon,
         "frp_mw": None if frp_mw is None else round(float(frp_mw), 2), "confianca": confianca, "dia_noite": dia_noite}
    validar(f)
    return f


def validar(f: dict):
    if tuple(f) != CAMPOS:
        raise ValueError(f"campos fora do esquema: {list(f)}")
    if f["fonte"] not in FONTES or f["satelite"] not in SATELITES:
        raise ValueError(f"fonte/satélite desconhecido: {f['fonte']}/{f['satelite']}")
    if not (-90 <= f["lat"] <= 90 and -180 <= f["lon"] <= 180):
        raise ValueError("coordenada fora do intervalo")
    if f["confianca"] not in CONFIANCAS or f["dia_noite"] not in DIA_NOITE:
        raise ValueError(f"confiança/dia-noite inválido: {f['confianca']}/{f['dia_noite']}")
    if f["frp_mw"] is not None and f["frp_mw"] < 0:
        raise ValueError("FRP negativo")
    if len(f["datahora_utc"]) != 20 or not f["datahora_utc"].endswith("Z"):
        raise ValueError(f"data/hora fora do formato: {f['datahora_utc']}")


def no_bbox(lat, lon, bbox) -> bool:
    o, s, l, n = bbox
    return s <= lat <= n and o <= lon <= l
