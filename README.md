# Dalila — Agent IA Conseil aux Investisseurs (AFI Tunisie)

**ESPRIT × AFI Agentic Hackathon — Thématique 1 (Investor Advisor)**

Dalila est l'assistant agentique multilingue (8 langues dont le tunisien arabe/arabizi, écrit + voix) de l'**Agence Foncière Industrielle (AFI)** de Tunisie. Elle accompagne les investisseurs sur 3 piliers métier :
1. **Choix du lot & voisinage** : recherche sur la base réelle `afi.db`, commodités, compatibilité d'activités selon les 23 cahiers des charges de zones industrielles.
2. **Avantages fiscaux & financiers** : zones de développement régional, subventions État jusqu'à 85 % (APII), exonérations, orientation APII / APIA / TIA / FIPA.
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
