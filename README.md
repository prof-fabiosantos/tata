# Tatá — focos de calor na Amazônia

**Tatá** quer dizer “fogo” em tupi (nome provisório).

O Tatá monitora os focos de calor na Amazônia Legal com dados abertos de satélite: Copernicus Sentinel-3 SLSTR (FRP de nível 2) como fonte principal e VIIRS (NASA FIRMS) como complemento. Os focos são agregados em hexágonos H3 e cruzados com terras indígenas, unidades de conservação e alertas de desmatamento DETER. Cada hexágono recebe uma faixa de atenção (Jev/TypeSafe, conferida por regra), e um agente (Jev + Gemini) responde perguntas só com esses dados.

Projetos irmãos: [Pytu](https://pytu.ia.br/), [Akub](https://akub-alpha.vercel.app/) e [Mirá](https://mira.eco.br/).

> Em construção. Este README será completado ao fim do MVP com as fontes, as licenças, a operação e os limites.

## Estrutura

```
api/            agente (FastAPI, função Python no Vercel): /api/status, /api/agente
ingestao/       ingestão diária (GitHub Actions): Sentinel-3 FRP, FIRMS, H3, contexto, faixas
scripts/        preparo único das camadas de contexto
config/         parâmetros (recorte, H3, deduplicação, raio, limiares)
public/         site estático (Leaflet + h3-js) e public/data/ gerado pela ingestão
tests/          testes (pytest)
```

## Rodar localmente

```bash
python -m venv .venv
.venv\Scripts\activate               # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env               # Windows (Linux/macOS: cp) — preencha as chaves
uvicorn api.index:app --reload --port 8000
```

Abra http://localhost:8000. Sem chaves, `/api/status` responde `{"jev":"simulado","redacao":"template"}`.
