"""Vercel Blob (store público "tata-dados"): onde ficam os dados do site e o estado da ingestão.

Caminhos no Blob espelham os locais:
    public/data/<x>  ↔  data/<x>     o que o site e o agente leem
    dados/<x>        ↔  dados/<x>    estado da ingestão (detecções brutas, último DETER, cache do Jev)

Cada execução:
  1. baixar_estado(): traz do Blob o que a ingestão precisa para continuar de onde parou e devolve
     o hash de cada arquivo baixado;
  2. sincronizar(baixados): envia o que é novo ou mudou em relação ao Blob (o estado.json por último,
     para o site nunca ver um estado novo com hexágonos antigos) e apaga do Blob o estado que sumiu
     localmente (dias brutos podados). As camadas fixas do repositório não são enviadas.
Credencial: BLOB_READ_WRITE_TOKEN (GitHub Actions secret; a Vercel já tem no projeto).
"""
import hashlib
import mimetypes
import os
from pathlib import Path

from .comum import RAIZ, log

ESTADO = ["dados/deteccoes/", "dados/deter_ultimo.json.gz", "dados/jev_perfis.json", "data/historico/diario/"]
PASTAS = {"public/data": "data", "dados": "dados"}
FIXOS = ("public/data/contexto/amazonia_legal.geojson", "public/data/contexto/estados.geojson",
         "public/data/contexto/uc.geojson", "public/data/contexto/ti.geojson", "public/data/contexto/municipios.json",
         "public/data/contexto/meta.json")
FIXOS_PASTA = "dados/contexto/"
CACHE_SEGUNDOS = 60


def ativo() -> bool:
    return bool(os.getenv("BLOB_READ_WRITE_TOKEN")) and os.getenv("TATA_BLOB", "1") != "0"


def _sdk():
    from vercel.blob import sync
    return sync


def local_para_blob(rel: str) -> str | None:
    rel = rel.replace("\\", "/")
    if rel in FIXOS or rel.startswith(FIXOS_PASTA):
        return None
    for pasta, prefixo in PASTAS.items():
        if rel.startswith(pasta + "/"):
            return prefixo + rel[len(pasta):]
    return None


def blob_para_local(pathname: str) -> Path:
    for pasta, prefixo in PASTAS.items():
        if pathname.startswith(prefixo + "/"):
            return RAIZ / (pasta + pathname[len(prefixo):])
    raise ValueError(f"caminho fora do esperado: {pathname}")


def baixar_estado() -> dict[str, str]:
    b, baixados = _sdk(), {}
    for prefixo in ESTADO:
        for item in b.query_blobs(prefix=prefixo):
            destino = blob_para_local(item.pathname)
            destino.parent.mkdir(parents=True, exist_ok=True)
            corpo = b.get_blob(item.url, access="public").body
            destino.write_bytes(corpo)
            baixados[destino.relative_to(RAIZ).as_posix()] = hashlib.sha256(corpo).hexdigest()
    log(f"Blob: {len(baixados)} arquivos de estado baixados")
    return baixados


def fotografar() -> dict[str, str]:
    fotos = {}
    for pasta in PASTAS:
        base = RAIZ / pasta
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file():
                rel = p.relative_to(RAIZ).as_posix()
                if local_para_blob(rel):
                    fotos[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return fotos


def sincronizar(antes: dict[str, str]) -> dict:
    b = _sdk()
    depois = fotografar()
    enviar = sorted((r for r, h in depois.items() if antes.get(r) != h), key=lambda r: (r == "public/data/estado.json", r))
    apagar = sorted(r for r in antes if r not in depois)
    for rel in enviar:
        corpo = (RAIZ / rel).read_bytes()
        tipo = "application/json" if rel.endswith(".json") else (mimetypes.guess_type(rel)[0] or "application/octet-stream")
        b.put_blob(local_para_blob(rel), corpo, access="public", content_type=tipo, allow_overwrite=True,
                   cache_control_max_age=CACHE_SEGUNDOS)
    if apagar:
        b.delete_blob([local_para_blob(r) for r in apagar])
    log(f"Blob: {len(enviar)} enviados, {len(apagar)} apagados")
    return {"enviados": len(enviar), "apagados": len(apagar)}
