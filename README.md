# Tatá — focos de calor na Amazônia

**Tatá** quer dizer “fogo” em tupi (nome provisório).

O Tatá mostra onde os satélites detectaram focos de calor na Amazônia Legal nas últimas 24 horas, 7 dias e 30 dias, e cruza esses focos com **terras indígenas**, **unidades de conservação** e **desmatamento recente** (DETER). Cada área de ~36 km² recebe uma faixa de atenção (baixa, moderada, alta ou crítica) por uma regra explícita, conferida pelo Jev (TypeSafe), e um agente (Jev + Gemini) responde perguntas só com esses dados.

- **Site:** https://tata-black.vercel.app
- **Projetos irmãos:** [Pytu](https://pytu.ia.br/) (qualidade do ar e fogo no Amazonas), [Akub](https://akub-alpha.vercel.app/) (calor urbano em Manaus) e [Mirá](https://mira.eco.br/) (onde plantar árvores em Manaus)
- **Autor:** Prof. Dr. Fabio Santos (EST/UEA e LSI) · fssilva@uea.edu.br

> Foco de calor é um ponto quente visto pelo satélite, **não a confirmação de um incêndio**. Nuvens escondem focos, e cada satélite só vê o que queima na hora da passagem.

---

## Sumário

1. [Fontes de dados e licenças](#1-fontes-de-dados-e-licenças)
2. [Como funciona](#2-como-funciona)
3. [Faixas de atenção](#3-faixas-de-atenção)
4. [O agente](#4-o-agente)
5. [Estrutura do repositório](#5-estrutura-do-repositório)
6. [Rodar localmente](#6-rodar-localmente)
7. [Variáveis de ambiente](#7-variáveis-de-ambiente)
8. [Operação (Actions, Blob, Vercel)](#8-operação-actions-blob-vercel)
9. [Testes](#9-testes)
10. [Limitações conhecidas](#10-limitações-conhecidas)
11. [Fase 2](#11-fase-2)

---

## 1. Fontes de dados e licenças

| Dado | Fonte | Acesso | Licença |
|---|---|---|---|
| Focos e FRP (principal) | Copernicus **Sentinel-3 SLSTR Level-2 FRP** (`SL_2_FRP___`), S3A e S3B, pixel ~1 km | [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/): catálogo OData (público) e download com token do Keycloak | [Termos Copernicus](https://dataspace.copernicus.eu/terms-and-conditions): uso livre com atribuição |
| Focos (complemento) | **VIIRS** S-NPP, NOAA-20 e NOAA-21 (375 m), produto NRT | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/), API de área com `FIRMS_MAP_KEY` | dados abertos da NASA, com citação |
| Desmatamento recente | Alertas **DETER** (INPE), camada `deter-amz:deter_amz` | WFS do [TerraBrasilis](https://terrabrasilis.dpi.inpe.br/) | [CC BY-SA 4.0](https://www.terrabrasilis.dpi.inpe.br/?p=1216) |
| Unidades de conservação | **CNUC/MMA**, polígonos 2025_08 | [dados.mma.gov.br](https://dados.mma.gov.br/dataset/unidadesdeconservacao) | CC BY |
| Terras indígenas | **FUNAI**, Coordenação de Geoprocessamento: camada `tis_poligonais` (667 TIs no Brasil, 411 na Amazônia Legal; baixada em 29/11/2026; atualização mensal) | [página de geoprocessamento](https://www.gov.br/funai/pt-br/atuacao/terras-indigenas/geoprocessamento-e-mapas), “Terras Indígenas no Brasil (shp)”, baixado à mão (ver §8) | a página permite reproduzir “desde que citada a fonte”; o rodapé do portal indica CC BY-ND 3.0 (ver abaixo) |
| Municípios, estados e limite | **IBGE**, Amazônia Legal 2024 + API de localidades | [geoftp do IBGE](https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/amazonia_legal/2024/) | uso livre com citação |
| Mapa de fundo | © colaboradores do OpenStreetMap | tiles OSM | ODbL |

Por ser CC BY-SA, o que o Tatá publica derivado do DETER (pontos e marcações por área) segue a mesma licença.

**Terras indígenas:** a seção de geoprocessamento da FUNAI diz que o conteúdo “poderá ser reproduzido desde que citada a fonte”, mas o rodapé genérico do portal gov.br/funai indica CC BY-ND 3.0 (sem derivações). O Tatá simplifica os polígonos para o mapa e marca as áreas próximas; adotamos a regra específica da seção de dados e citamos a fonte. A confirmação formal com a FUNAI fica pendente.

**Por que dois satélites.** O Sentinel-3 passa por volta das 10h e das 22h (hora local), e o fogo na Amazônia costuma ser mais forte à tarde. O VIIRS passa por volta das 13h30 e da 1h30.

**Sentinel-3: o que vimos nos dados (29/11/2026).**
- Cada passagem existe em duas versões: **NR** (quase em tempo real, ~1,5 h depois, ~2 MB) e **NT** (definitiva, ~33 h depois, ~70 MB). O Tatá aceita as duas e fica com a NT quando ela sai.
- O fluxo NR ficou parado no CDSE de 27/11 às 21h57 UTC em diante. Nesses períodos, o Sentinel-3 chega com ~1,5 dia de atraso e o VIIRS segura a atualização.
- O token do cliente OAuth do Sentinel Hub (o mesmo do Pytu e do Akub) recebe **401** no download OData. Por isso o Tatá usa usuário e senha da conta (`CDSE_USERNAME`/`CDSE_PASSWORD`, `client_id=cdse-public`).
- Só o arquivo de medição é baixado, pela API de nós do OData (0,5–1 MB por trecho). Ele muda com a versão do produto, conferida em arquivos reais:
  - **NT** (baseline 005, ESA): `FRP_in.nc`, com `latitude`, `longitude`, `time` (µs desde 2000-01-01 UTC), `FRP_MWIR` (MW), `Day_night` e `classification`. Não tem variável de confiança.
  - **NR** (baseline 003, EUMETSAT): `FRP_MWIR1km_standard.nc`, o "FRP de referência", com as mesmas variáveis de posição, tempo e FRP, mais `confidence_class_MWIR` (baixa, nominal, alta) e `solar_zenith` (dia se < 85°, a mesma regra do NT). O produto traz ainda arquivos alternativos (MWIR alternativo, SWIR 500 m, combinado), não usados.
- Pontos classificados como queima de gás, vulcão, indústria ou painel solar são descartados.
- Alguns produtos NT do S3B (25 e 26/11/2026) vêm com o arquivo numa pasta interna anômala que a API de nós não serve; nesses casos o produto inteiro (~70 MB) é baixado e o arquivo é extraído. Trechos curtos de fim de órbita às vezes não têm arquivo nenhum e ficam como falha parcial.

---

## 2. Como funciona

```
GitHub Actions (4×/dia)                                Vercel
┌──────────────────────────────────────────┐          ┌───────────────────────────────┐
│ ingestao/rodar.py                        │          │ public/  site estático         │
│  1. baixa o estado do Blob               │          │   Leaflet + h3-js              │
│  2. Sentinel-3 FRP (CDSE) + VIIRS (FIRMS)│          │ api/index.py  agente (FastAPI) │
│  3. esquema único, deduplicação          │          │   Jev → ferramentas → Gemini   │
│  4. H3 res. 6 e 5, janelas, tendência    │  Vercel  └──────────────┬────────────────┘
│  5. contexto (TI, UC, município) + DETER │   Blob                 │ lê
│  6. faixas (regra + Jev)                 │──────────▶  data/*.json  ◀┘
│  7. envia só o que mudou                 │  tata-dados
└──────────────────────────────────────────┘
```

**Esquema único de foco:** `id, fonte, satelite, sensor, datahora_utc, lat, lon, frp_mw, confianca, dia_noite` (`ingestao/esquema.py`).

**Deduplicação** (`ingestao/dedup.py`, parâmetros em `config/tata.json`): duas detecções viram um foco só se vêm de **satélites diferentes**, a até 1 km e 60 min uma da outra, com casamento um a um. Pixels vizinhos de uma mesma passagem continuam focos distintos (uma frente de fogo ocupa vários pixels). Nada é apagado: cada detecção guarda a fonte e o grupo. Nos dados de 28/11, NOAA-20 e NOAA-21 juntos deram 14.638 detecções e 11.660 focos únicos.

**Hexágonos H3** (`ingestao/agregar_h3.py`): a base é a resolução 6 (~36 km²); a 5 (~250 km²) sai do hexágono pai e é a que o mapa mostra de longe. Por área e janela: focos únicos, detecções, FRP somado e máximo (o FRP de um foco único é o maior entre suas detecções), satélites e horário da última detecção. As janelas de 7 e 30 dias somam agregados por **dia UTC**; a de 24 h é contínua.

**Histórico e tendência:** um agregado por dia em `data/historico/diario/`. A tendência compara os últimos 7 dias com os 7 anteriores e só vale com 14 dias de histórico; antes disso, aparece como “sem base suficiente”.

**Contexto** (`scripts/contexto/preparar.py`, roda à mão): cada um dos ~129 mil hexágonos res. 6 da Amazônia Legal recebe município, UF e as marcações dentro/a até 10 km de TI e de UC. O DETER entra a cada execução (90 dias), por grupo: desmatamento (corte raso, vegetação, mineração), degradação (degradação, corte seletivo) e cicatriz de queimada.

---

## 3. Faixas de atenção

Regra em `config/tata.json → risco` (a página Sobre mostra a regra em uso). **Limiares iniciais, ainda não calibrados.**

| Sinal | Pontos |
|---|---|
| Intensidade média: ≥ 3 focos em 24 h (10 em 7 d, 25 em 30 d) ou FRP máx. ≥ 30 MW | 1 |
| Intensidade alta: ≥ 10 focos em 24 h (30 em 7 d, 80 em 30 d) ou FRP máx. ≥ 100 MW | 2 |
| Alerta DETER de **desmatamento** em 90 dias na mesma área | 2 |
| Dentro de TI ou UC, ou a até 10 km | 1 |
| Tendência de alta: 7 d ≥ 2× os 7 d anteriores, com ≥ 5 focos | 1 |

Faixas: 0 baixa · 1–2 moderada · 3 alta · ≥ 4 crítica.

**O Jev** (mesmo padrão do Pytu): cada área vira um *perfil* de sinais (no máximo 24 combinações). O Jev recebe a pontuação de cada perfil numa única chamada e escolhe a faixa. O servidor confere pela regra e, se divergir, vale a regra (status “corrigida”). Sem chave ou com o Jev fora do ar, vale a regra (status “regra”). O Jev escolhe a faixa; ele não produz números. No teste de 29/11, 23 dos 24 perfis foram confirmados.

---

## 4. O agente

Mesmo fluxo do Mirá e do Akub (`api/_agente/`):

1. **Jev** interpreta a pergunta: intenção (focos num município, perto de um ponto, áreas críticas, tendência, explicar a área selecionada, como funciona, fora do tema) e janela.
2. **Código** acha município, estado ou coordenadas no texto (ou usa a área selecionada no mapa) e chama a ferramenta: `focos_por_municipio`, `focos_perto_de(lat, lon, raio_km)`, `hexagonos_criticos(janela)`, `tendencia(municipio)` ou `area(h3)`. Junta sempre as fontes (satélites e horário da última passagem) e os limites do dado.
3. **Gemini** (`gemini-2.5-flash`, reserva `gemini-2.5-flash-lite`) redige só com esses FATOS.
4. **Servidor** confere cada número do texto contra os fatos; se algum não tiver fonte, vai a versão de modelo (template).

Limite por visitante: 6 perguntas por minuto e 60 por dia. Sem chaves, o agente funciona com o Jev simulado e o texto de modelo.

---

## 5. Estrutura do repositório

```
tata/
├── api/                     agente (função Python na Vercel)
│   ├── index.py             FastAPI: /api/status, /api/agente
│   └── _agente/             jev.py, gemini.py (do Mirá), dados.py (ferramentas), decisao.py
├── ingestao/                roda no GitHub Actions (fora da Vercel)
│   ├── cdse.py, frp_s3.py, sentinel3.py   Sentinel-3 FRP
│   ├── firms.py             VIIRS
│   ├── esquema.py, dedup.py, armazem.py, agregar_h3.py
│   ├── contexto.py, deter.py, risco.py, publicar.py
│   ├── blob.py              Vercel Blob
│   └── rodar.py             orquestra tudo
├── scripts/contexto/preparar.py   camadas de contexto (roda à mão)
├── config/tata.json         recorte, H3, deduplicação, raio, DETER, regra das faixas, endereço do Blob
├── dados/contexto/          tabela hexágono → município/TI/UC (usada pela ingestão)
├── public/                  site: index.html, sobre.html, app.js, agente.js, estilo.css, config.js
│   └── data/contexto/       camadas fixas (limite, estados, UCs, TIs, municípios)
├── tests/                   pytest, com amostras reais em tests/fixtures/
└── .github/workflows/       ingestao.yml (agendada) e testes.yml
```

Os dados gerados (`public/data/*.json`, `dados/deteccoes/`, histórico) **não vão para o Git**: ficam no Vercel Blob.

---

## 6. Rodar localmente

```bash
python -m venv .venv
.venv\Scripts\activate                       # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements-ingestao.txt -r requirements.txt
copy .env.example .env                       # Windows (Linux/macOS: cp) — e preencha
```

**Ingestão** (grava em `public/data/` e `dados/`):

```bash
set TATA_BLOB=0                              # trabalha só com arquivos locais (sem mexer no Blob)
python -m ingestao.rodar                     # execução normal (~2–3 min)
python -m ingestao.rodar --retroativo 15     # carga inicial com 15 dias de histórico
```

**Site e agente:**

```bash
uvicorn api.index:app --reload --port 8000
```

Abra http://localhost:8000. Em `localhost`, o site lê `public/data/`; em produção, o Blob (`public/config.js`).

**Camadas de contexto** (raramente):

```bash
pip install -r requirements-contexto.txt
python scripts/contexto/preparar.py --tis cache\contexto\<arquivo-da-funai>.zip
```

---

## 7. Variáveis de ambiente

| Variável | Onde | Para quê |
|---|---|---|
| `CDSE_USERNAME`, `CDSE_PASSWORD` | Actions | conta do CDSE (e-mail e senha), para baixar o FRP. Conta sem verificação em duas etapas |
| `FIRMS_MAP_KEY` | Actions | VIIRS ([pedir a chave](https://firms.modaps.eosdis.nasa.gov/api/map_key/)) |
| `TYPESAFE_API_KEY` | Actions e Vercel | Jev: faixas (Actions) e interpretação das perguntas (Vercel) |
| `BLOB_READ_WRITE_TOKEN` | Actions (a Vercel já tem) | gravar no store `tata-dados` |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_MODEL_RESERVA`, `GEMINI_TIMEOUT` | Vercel | redação do agente |
| `JEV_MOCK`, `GEMINI_MOCK` | local/testes | `1` = simulado |
| `LIMIAR_CONFIANCA`, `LIMITE_POR_MINUTO`, `LIMITE_POR_DIA` | Vercel | regras do agente |
| `TATA_BLOB` | local | `0` desliga o Blob |
| `TATA_DADOS_URL` | opcional | força o endereço de onde o agente lê os dados |

Nenhum segredo vai para o repositório. O `.env.example` só tem nomes e valores não sensíveis. Para cadastrar um secret no PowerShell, use `gh secret set NOME --body 'valor'` (pela entrada padrão, o PowerShell 5.1 acrescenta uma quebra de linha ao valor).

---

## 8. Operação (Actions, Blob, Vercel)

- **Ingestão:** `.github/workflows/ingestao.yml`, às 05h40, 10h40, 17h40 e 22h10 UTC (logo depois das passagens e da latência de publicação). Também roda à mão pela aba Actions, com o campo “dias retroativos” para a carga inicial. Os crons do GitHub podem atrasar alguns minutos.
- **Blob:** store público `tata-dados` (região gru1). `data/` é o que o site lê; `dados/` é o estado da ingestão (detecções brutas dos últimos 5 dias, último DETER, cache do Jev). Cada execução envia só o que mudou, com cache de 60 s, e o `estado.json` por último.
- **Vercel:** projeto `tata` (preset Other, `"framework": null` no `vercel.json`: o preset FastAPI quebrava as rotas `/api`). Cada push na `main` publica; branch e PR geram prévia. A ingestão não gera deploy.
- **Se uma fonte falhar,** a outra continua e o `estado.json` registra a falha; a interface mostra “indisponível nesta atualização”. Se o DETER falhar, vale a última consulta, com a data dela. Se as duas fontes de focos falharem, a execução termina com erro no Actions.
- **Terras indígenas:** o GeoServer da FUNAI recusa clientes automatizados (HTTP 403). Baixe o shapefile no navegador e rode `scripts/contexto/preparar.py --tis <arquivo>`.
- **Diagnóstico:** `https://tata-black.vercel.app/api/status` deve responder `{"jev":"TypeSafe","redacao":"Gemini"}`; o `estado.json` no Blob mostra a situação de cada fonte.

---

## 9. Testes

```bash
python -m pytest -q tests
```

Sem rede e sem chaves. Usam amostras reais em `tests/fixtures/`: dois `FRP_in.nc` reduzidos do Sentinel-3B, CSVs do FIRMS e alertas do DETER. Cobrem o parser do FRP, a padronização FIRMS/Sentinel-3, a deduplicação, a agregação H3, o armazém, as flags de contexto, a regra das faixas e a conferência do Jev, as saídas do site, o Blob e o agente. Rodam a cada push (`testes.yml`).

---

## 10. Limitações conhecidas

- Foco de calor não é incêndio confirmado; um incêndio grande aparece como vários focos.
- Nuvens e fumaça densa escondem focos. Os satélites só veem o que queima na hora da passagem.
- O pixel tem ~1 km (Sentinel-3) ou 375 m (VIIRS). A posição é o centro do pixel.
- O Sentinel-3 detecta bem menos focos que o VIIRS (fogos menores escapam a ele). Compare tendências com cuidado e prefira a mesma fonte.
- Por causa das passagens, quase nunca há detecções do Sentinel-3 e do VIIRS a menos de 1 h uma da outra. A deduplicação atua sobretudo entre os três VIIRS.
- A janela de 7 dias é por dia UTC e inclui hoje, que pode estar incompleto.
- O DETER público tem alguns dias de atraso.
- Os números do Tatá não são os do INPE (Programa Queimadas), que usa outra combinação de satélites e um satélite de referência.
- Os limiares das faixas são iniciais e não foram calibrados com dados de campo.
- O agente confere a **presença** de cada número nos fatos, não se ele está no lugar certo (limite herdado do Mirá). O Gemini não é determinístico.
- Camada de TIs: arquivo baixado à mão da FUNAI (o GeoServer recusa acesso automatizado); para atualizar, baixe de novo e rode o preparo. As TIs “em estudo” só existem como pontos e ficam de fora das marcações.

---

## 11. Fase 2

A arquitetura já separa coleta, esquema, agregação e publicação, então novas fontes entram como novos módulos em `ingestao/`:

- **Fumaça e emissões:** CAMS GFAS e Sentinel-5P (CO, aerossóis), com link para a qualidade do ar no Pytu.
- **Área queimada:** C3S/Copernicus Land (Sentinel-3 OLCI) e dNBR com Sentinel-2 sob demanda.
- **Sentinel-1 (SAR):** cicatrizes sob nuvem.
- **Alertas por notificação.**
