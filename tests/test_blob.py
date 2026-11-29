"""Mapeamento entre arquivos locais e caminhos no Vercel Blob (sem rede)."""
from ingestao import blob


def test_mapeamento_ida_e_volta():
    assert blob.local_para_blob("public/data/hex_24h_r6.json") == "data/hex_24h_r6.json"
    assert blob.local_para_blob("dados/deteccoes/2026-11-29.csv") == "dados/deteccoes/2026-11-29.csv"
    assert blob.blob_para_local("data/estado.json").as_posix().endswith("public/data/estado.json")


def test_camadas_fixas_nao_vao_para_o_blob():
    assert blob.local_para_blob("public/data/contexto/uc.geojson") is None
    assert blob.local_para_blob("public/data/contexto/municipios.json") is None
    assert blob.local_para_blob("dados/contexto/celulas_res6.json.gz") is None
    assert blob.local_para_blob("public/data/contexto/deter.json") == "data/contexto/deter.json"
    assert blob.local_para_blob("public/index.html") is None


def test_desligado_sem_token(monkeypatch):
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    assert not blob.ativo()
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "x")
    monkeypatch.setenv("TATA_BLOB", "0")
    assert not blob.ativo()
