"""Nomes dos produtos SL_2_FRP___ e escolha de uma versão por trecho (nomes reais do catálogo)."""
from ingestao.cdse import escolher_versoes, filtro_busca, ler_nome

NR = "S3B_SL_2_FRP____20261127T150653_20261127T150953_20261127T164453_0179_127_196______MAR_O_NR_003.SEN3"
NT = "S3B_SL_2_FRP____20261127T150653_20261127T150953_20261129T003205_0179_127_196_3240_ESA_O_NT_005.SEN3"
OUTRO = "S3A_SL_2_FRP____20261127T140434_20261127T140734_20261127T154348_0179_146_338______MAR_O_NR_003.SEN3"


def test_ler_nome():
    n = ler_nome(NR)
    assert (n["missao"], n["timeliness"], n["baseline"]) == ("S3B", "NR", "003")
    assert n["inicio"].isoformat() == "2026-11-27T15:06:53+00:00"
    assert ler_nome(NT)["timeliness"] == "NT"
    assert ler_nome("S3B_OL_1_EFR____20261127T150653_x.SEN3") is None


def test_nt_substitui_nr_do_mesmo_trecho():
    v = escolher_versoes([{"Name": NR, "Id": "a"}, {"Name": NT, "Id": "b"}, {"Name": OUTRO, "Id": "c"}])
    assert [p["Id"] for p in v] == ["c", "b"]  # ordem por início da passagem


def test_so_nr_quando_nt_ainda_nao_saiu():
    assert [p["Id"] for p in escolher_versoes([{"Name": NR, "Id": "a"}])] == ["a"]
    assert escolher_versoes([{"Name": NR, "Id": "a"}], aceitas=("NT",)) == []


def test_filtro_busca():
    import datetime as dt
    t = dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc)
    s = filtro_busca([-74, -18.1, -43.9, 5.3], t, t + dt.timedelta(days=1))
    assert "SL_2_FRP___" in s and "POLYGON((-74 -18.1,-43.9 -18.1" in s and "2026-11-29T00:00:00.000Z" in s



def test_extrair_frp_de_pasta_aninhada(tmp_path):
    """Empacotamento anômalo visto em produtos NT do S3B: FRP_in.nc em data/WORK/PUG_.../<número>/."""
    import zipfile

    from ingestao.cdse import extrair_do_zip
    z = tmp_path / "produto.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(NT + "/data/WORK/PUG_S3B_SL_2_FRP-03.51/100064647/FRP_an.nc", b"outro")
        f.writestr(NT + "/data/WORK/PUG_S3B_SL_2_FRP-03.51/100064647/FRP_in.nc", b"conteudo")
    assert extrair_do_zip(z, tmp_path / "frp.nc") == 8
    assert (tmp_path / "frp.nc").read_bytes() == b"conteudo"


def test_extrair_do_zip_formato_nr(tmp_path):
    """NR (baseline 003) não tem FRP_in.nc: o arquivo de medição é FRP_MWIR1km_standard.nc."""
    import zipfile

    from ingestao.cdse import extrair_do_zip
    z = tmp_path / "nr.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(NR + "/FRP_MWIR1km_alternative.nc", b"alternativo")
        f.writestr(NR + "/FRP_MWIR1km_standard.nc", b"padrao")
        f.writestr(NR + "/FRP_SWIR500m.nc", b"swir")
    extrair_do_zip(z, tmp_path / "frp.nc")
    assert (tmp_path / "frp.nc").read_bytes() == b"padrao"
