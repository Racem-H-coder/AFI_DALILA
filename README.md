# Dalila — Agent IA Conseil aux Investisseurs (AFI Tunisie)

**ESPRIT × AFI Agentic Hackathon — Thématique 1 (Investor Advisor)**

Dalila est l'assistant agentique multilingue (8 langues dont le tunisien arabe/arabizi, écrit + voix) de l'**Agence Foncière Industrielle (AFI)** de Tunisie. Elle accompagne les investisseurs sur 3 piliers métier :
1. **Choix du lot & voisinage** : recherche sur la base réelle `afi.db`, commodités, compatibilité d'activités selon les 23 cahiers des charges de zones industrielles.
2. **Avantages fiscaux & financiers** : zones de développement régional, incitations de développement régional (TIA : prime d'investissement, infrastructures, exonérations), orientation APII / APIA / TIA / FIPA.
3. **Procédures & 8 services officiels AFI** : accompagnement guidé (acquisition, enchères, attestations, hypothèque, mainlevée, contrat final, leasing, copie conforme).

## Structure du projet

```text
agentic_ai_AFI/
├── data/
│   ├── afi.sql                     # Dump officiel MariaDB AFI (13 tables)
│   ├── afi.db                      # Base SQLite générée par backend/db/import_sql.py
│   ├── dalila_ontology.ttl         # Ontologie OWL 2 / RDF (9 familles de concepts)
│   ├── cahier_charges/             # 23 PDFs officiels des cahiers des charges des zones
│   └── zone_cahiers_index.json     # Index structuré des 23 cahiers des charges
├── docs/reference/                 # Cahier des charges Dalila, DALILA.pptx, logo & charte AFI
├── backend/                        # API FastAPI (compatible POST /carte/chatbot)
│   ├── main.py
│   ├── config.py
│   ├── requirements.txt
│   ├── db/
│   │   ├── import_sql.py           # Conversion data/afi.sql -> data/afi.db
│   │   └── index_cahiers.py        # Extraction & indexation des 23 PDFs
│   ├── services/
│   └── tests/
├── frontend/                       # Interface React + Vite + Tailwind (Charte AFI, RTL/LTR)
│   └── public/assets/              # dalila-mascot.png, logo-afi.png, brand-palette.json
├── .env.example                    # Variables d'environnement (clés API hors code)
└── README.md
```

## Démarrage rapide

### 1. Configuration des clés API
```bash
cp .env.example .env
# Renseigner GROQ_API_KEY et/ou GEMINI_API_KEY dans .env
```

### 2. Backend (Python 3.11+ / FastAPI)
```bash
pip install -r backend/requirements.txt
python backend/db/import_sql.py
python backend/db/index_cahiers.py
uvicorn backend.main:app --reload --port 8000
```

### 3. Frontend (React + Vite + Tailwind)
```bash
cd frontend
npm install
npm run dev
```


## Conversation discovery and client insights

The advisor tracks the question it actually asked, interprets short answers in that context, respects skipped discovery questions, and retains confirmed requirements when the user refines the search. Cost estimates require a user-stated area and an identified target; example areas are not treated as requirements. Business objections lead to a budget or tradeoff question.

Client insights live in a separate SQLite database, `data/client_insights.db`, rather than changing the AFI inventory. They contain pseudonymous conversation IDs, structured business preferences, correction provenance, and authenticated staff outcomes. A conversation is not a verified unique person. Raw audio, conversation text, names and contact details are not stored in this insights database; existing operational chat logging remains separate.

Open `#/admin`, sign in with `AFI_ADMIN_TOKEN`, and select **Client insights** for sector, requested-region, budget, market and language graphs, ranked opportunities, observation history, CSV export and outcome recording. The token is entered by staff and stays in browser session storage; it is never bundled in frontend assets. Unknown preferences remain visible as unknown. The score is an explainable qualification heuristic, not a conversion probability or profit forecast. Declared budget is never counted as revenue. Verified revenue and optional costs must be recorded by authenticated staff before profit can be calculated.

Install backend dependencies with `python -m pip install -r backend/requirements.txt` and restart the backend after upgrading. `langdetect==1.0.9` provides a local broad-language fallback alongside the Derja rules. Ten language/dialect modes have localized discovery templates (fr, en, ar, tn, dz, ly, de, tr, es, it). Other detected languages use the configured model within its budget and explicitly fall back to English if unavailable; universal native-level coverage is not certified. Spanish and Italian site controls fall back to English where untranslated.

Fast reviewed replies are the default (`CHAT_REWRITE_ENABLED=false`). Set it to true to enable verified model rewriting; `CHAT_MODEL_BUDGET_SECONDS=4` bounds model admission and local inference transport. Model prose is buffered until factual verification, then streamed. Cold startup, long recordings, overloaded hardware and provider failures cannot guarantee constant latency.

ASR keeps its raw transcript, exposes uncalibrated word/segment diagnostics, and issues short-lived recognition receipts. Uncertain results enter an editable review step and cannot update search requirements until reviewed. `WHISPER_WORD_TIMESTAMPS=true` enables word diagnostics; disabling it sacrifices this evidence and is not recommended by the synthetic regression benchmark. At most one quality-triggered retry is allowed. Voice model warmup shares ASR admission, and overlapping recordings receive `STT_BUSY` promptly rather than waiting behind another decode. Native decoder execution cannot be forcibly cancelled in a worker thread.

The chat offers a business-insights control. Disabling it excludes new turns; it does not delete older records. Staff can delete a conversation profile and its associated observations/events through the authenticated DELETE endpoint below. No analytics data is silently used to train a predictive model.

Staff API (existing `X-AFI-Admin-Token` authentication):

- `GET /api/admin/analytics/summary?days=30`
- `GET /api/admin/analytics/clients?limit=50&offset=0`
- `GET /api/admin/analytics/clients/{client_id}`
- `GET /api/admin/analytics/export.csv?limit=10000&offset=0`
- `PATCH /api/admin/analytics/clients/{client_id}/outcome` with `outcome` (open/won/lost), optional actual `revenue_dt`, optional actual `cost_dt`; monetary fields require won.
- `DELETE /api/admin/analytics/clients/{client_id}`

Relevant tests: `python -m pytest backend/tests/test_sales_discovery_analytics.py -q`. Tests use copied databases and cover discovery, corrections, localization, quote grounding, analytics integrity, outcome authentication, retries and concurrency. Synthetic speech exercises the decoder but cannot certify native Tunisian accuracy.
