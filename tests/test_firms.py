"""Padronização do FIRMS (VIIRS) com CSVs reais de 28/11/2026 (amostra dos arquivos públicos)."""
import pytest
from conftest import BBOX, FIXTURES

from ingestao import firms
from ingestao.esquema import CAMPOS


def ler(nome, produto=None):
    return firms.ler_csv((FIXTURES / nome).read_text(encoding="utf-8"), BBOX, produto)


def test_noaa20_no_esquema_unico():
    focos = ler("firms_noaa20_amostra.csv")
    assert len(focos) == 12  # 15 linhas, 3 fora da Amazônia Legal
    f = focos[0]
    assert tuple(f) == CAMPOS
    assert (f["fonte"], f["satelite"], f["sensor"]) == ("firms", "NOAA-20", "VIIRS")
    assert f["datahora_utc"].endswith("Z") and f["datahora_utc"][10] == "T"
    assert all(x["confianca"] in {"baixa", "nominal", "alta"} for x in focos)
    assert all(x["dia_noite"] in {"dia", "noite"} for x in focos)
    assert all(x["frp_mw"] is not None and x["frp_mw"] >= 0 for x in focos)


def test_noaa21_satelite_e_hora():
    focos = ler("firms_noaa21_amostra.csv")
    assert {f["satelite"] for f in focos} == {"NOAA-21"}
    # acq_time HHMM → HH:MM:00
    assert all(f["datahora_utc"][13] == ":" and f["datahora_utc"][-3:] == "00Z" for f in focos)


def test_csv_vazio_e_zero_focos_e_nao_erro():
    assert ler("firms_snpp_vazio.csv", "VIIRS_SNPP_NRT") == []


def test_resposta_de_erro_da_api_vira_falha():
    with pytest.raises(firms.ErroFirms):
        firms.ler_csv("Invalid MAP_KEY.", BBOX)
    with pytest.raises(firms.ErroFirms):
        firms.ler_csv("", BBOX)


def test_confianca_abreviada_da_api():
    txt = ("latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,daynight\n"
           "-3.1,-60.0,330.1,0.4,0.4,2026-11-28,1712,N21,h,2.0NRT,295.0,12.5,D\n")
    f = firms.ler_csv(txt, BBOX)[0]
    assert (f["confianca"], f["dia_noite"], f["datahora_utc"]) == ("alta", "dia", "2026-11-28T17:12:00Z")


def test_falha_de_um_satelite_nao_derruba_os_outros():
    respostas = {"VIIRS_NOAA20_NRT": (FIXTURES / "firms_noaa20_amostra.csv").read_text(encoding="utf-8"),
                 "VIIRS_NOAA21_NRT": "Invalid MAP_KEY."}

    class Sessao:
        def get(self, url, timeout):
            produto = next(p for p in respostas if f"/{p}/" in url)
            return type("R", (), {"status_code": 200, "text": respostas[produto]})()

    focos, sit = firms.coletar("chave", list(respostas), BBOX, 2, Sessao())
    assert len(focos) == 12
    assert sit["VIIRS_NOAA20_NRT"]["status"] == "ok" and sit["VIIRS_NOAA21_NRT"]["status"] == "falha"
    assert "chave" not in sit["VIIRS_NOAA21_NRT"]["erro"]
