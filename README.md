# Dalila — Conseil IA pour l'investissement industriel en Tunisie

**Comprendre un projet, préciser ses besoins et explorer le foncier industriel à partir de données vérifiables.**

Dalila est un prototype développé dans le cadre du **hackathon ESPRIT × AFI**, sur le thème de l'accompagnement des investisseurs. Il associe une interface conversationnelle, une carte des zones industrielles, des outils de recherche et des fonctions vocales, avec une attention particulière au tunisien en écriture arabe et en arabizi.

Ce projet de hackathon ne constitue ni un portail officiel de l'Agence Foncière Industrielle, ni un service de réservation ou de conseil réglementaire validé pour la production.

[Démo synthétique](#démo-locale-sans-données-privées) · [Installation complète](#installation-complète) · [Architecture](#architecture) · [Tests](#tests) · [Licences](#données-licences-et-attributions)

## Fonctions principales

| Besoin | Fonctionnement |
|---|---|
| Expliquer son projet progressivement | Questions sur l'activité, la localisation, la superficie et le budget ; suivi des réponses courtes et des corrections dans la conversation. |
| Chercher un terrain industriel | Recherche et comparaison de zones et de lots : disponibilité, superficie, prix renseigné et commodités à proximité. |
| Comprendre les compromis | Explication des critères non satisfaits et alternatives lorsqu'elles sont disponibles, sans les présenter comme des correspondances exactes. |
| Préparer ses démarches | Orientation vers les procédures et services AFI, documents de zone et organismes concernés ; pré-dossier PDF à vérifier. |
| Échanger dans plusieurs langues | Parcours en français, anglais, arabe et tunisien ; découverte localisée pour d'autres langues. La couverture varie selon la fonction et le moteur. |
| Utiliser la voix | Transcription locale avec faster-whisper par défaut, relecture des résultats incertains et lecture vocale configurable. |
| Analyser les demandes | Espace staff : préférences structurées, graphiques, export CSV et qualification explicable des opportunités, selon le consentement conversationnel. |

Exemples à explorer avec le backend et les données chargées :

- « نحب نعمل مشروع » : commencer par préciser le projet.
- « nheb nhel hanout » : clarifier l'activité avant de proposer du foncier industriel.
- « Je cherche 2 000 m² à Sfax pour une usine textile, budget foncier 500 000 DT. »
- « Finalement, 1 000 m² plutôt que 2 000. » : mettre à jour le besoin confirmé.
- « Résume les étapes d'acquisition dans un tableau. »

Les montants, disponibilités et conditions dépendent des données chargées et de leur date de mise à jour. Une réponse ne vaut pas offre commerciale ni validation de l'AFI.

## Architecture

```mermaid
flowchart TD
    UI[React : chat, carte, comparaison] --> API[API FastAPI]
    AUDIO[Audio utilisateur] --> STT[Transcription et diagnostic d'incertitude]
    STT --> REVIEW[Relecture et confirmation si nécessaire]
    REVIEW --> API
    API --> STATE[Langue, contexte et besoins confirmés]
    STATE --> TOOLS[Recherche, règles et documents]
    TOOLS --> DB[(Inventaire SQLite / MariaDB)]
    TOOLS --> RDF[Ontologie RDF/OWL et index des cahiers]
    TOOLS --> ANSWER[Réponse fondée sur les résultats]
    ANSWER --> MODEL[Reformulation LLM facultative et vérification]
    ANSWER --> UI
    MODEL --> UI
    STATE --> INSIGHTS[(Insights séparés, selon consentement)]
```

Les prix, superficies, statuts et calculs viennent des outils et de l'inventaire. L'ontologie enrichit l'interprétation sémantique ; elle ne remplace pas la base pour les valeurs courantes des lots.

La configuration par défaut utilise des réponses déterministes (`CHAT_REWRITE_ENABLED=false`). Une réponse du chat ne correspond donc pas nécessairement à un appel LLM. La reformulation peut être activée avec Ollama, Groq ou Gemini ; les contrôles de sortie et les réponses de repli réduisent les risques sans garantir l'absence d'erreur.

**Stack :** Python / FastAPI / Pydantic, SQLite ou MariaDB, RDFLib, faster-whisper, React 18, Vite 6, Tailwind CSS, Leaflet, Three.js et GSAP.

## Démo locale sans données privées

### Option A — Démo complète sur données synthétiques (Backend + Frontend)

Le script `backend/db/seed_demo.py` génère dans `data/` un jeu **100 % fictif** (zones et lots de démonstration, index des cahiers synthétiques, lexique tunisien et ontologie OWL/RDF), sans aucune base interne AFI ni clé API. Il refuse d'écraser une base existante sauf avec `--force`.

Prérequis : Git, Python 3.11+ et Node.js 22.12+ avec npm. Les commandes utilisent **PowerShell**.

```powershell
git clone https://github.com/Racem-H-coder/AFI_DALILA.git
cd AFI_DALILA
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item .env.example .env

# Générer le jeu synthétique dans data/ et lancer l'API
.\.venv\Scripts\python.exe -m backend.db.seed_demo
.\.venv\Scripts\python.exe -m uvicorn backend.app_frontend:app --host 127.0.0.1 --port 8000
```

Dans un second terminal, depuis la racine :

```powershell
cd frontend
npm ci
$env:VITE_DATA_MODE = 'live'
npm run dev -- --host localhost
```

### Option B — Démo frontend seul (`VITE_DATA_MODE=mock`)

Ce parcours utilise `frontend/src/mocks/` pour découvrir l'interface sans installer Python ni lancer l'API.

```powershell
cd AFI_DALILA/frontend
npm ci
$env:VITE_DATA_MODE = 'mock'
npm run dev -- --host localhost
```

Ouvrir l'adresse affichée par Vite, généralement **http://localhost:5173**. En mode `mock`, les écrans concernés affichent un badge de démonstration. Pour compiler le frontend : `npm run build`. Vite lit les variables `VITE_*` au démarrage et à la compilation ; ne jamais y placer de secret.

## Installation complète (sur données autorisées)

### 1. Préparer Python et la configuration

Depuis la racine, avec Python 3.11+ :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Adapter `.env` au poste et aux fournisseurs autorisés. Les clés cloud sont facultatives pour le parcours déterministe. Ne pas versionner `.env`.

### 2. Fournir les données autorisées

Une installation métier complète nécessite des ressources locales autorisées. Les copies de tests ne constituent pas un jeu de données public.

```text
data/
├── afi.sql                    # entrée d'import MariaDB, si disponible
├── afi.db                     # inventaire SQLite importé ou généré par seed_demo.py
├── cahier_charges/            # PDF autorisés pour les réponses documentaires
├── zone_cahiers_index.json    # index généré à partir de ces PDF
├── derja_lexicon.json         # lexique métier généré localement
└── dalila_ontology.ttl        # construite au premier chargement si absente
```

Si `data/afi.db` n'existe pas et qu'un export autorisé `data/afi.sql` a été fourni :

```powershell
.\.venv\Scripts\python.exe -m backend.db.import_sql
```

**L'import remplace la base SQLite cible si elle existe.** L'exécuter uniquement sur la base de travail prévue, après sauvegarde si nécessaire.

Construire ensuite les ressources disponibles :

```powershell
.\.venv\Scripts\python.exe -m backend.db.build_derja_lexicon
.\.venv\Scripts\python.exe -m backend.db.index_cahiers
```

L'indexation utilise `pypdf` pour l'extraction texte native ; pour les PDF scannés sous Windows, la rastérisation OCR optionnelle nécessite `pymupdf` (non inclus par défaut en raison de sa licence AGPLv3/commerciale). Des ressources locales, notamment `data/official_sources.json`, peuvent compléter les sources selon l'installation.

### 3. Lancer l'API et l'interface

Terminal backend, depuis la racine :

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app_frontend:app --host 127.0.0.1 --port 8000
```

Autre terminal, depuis la racine :

```powershell
cd frontend
npm ci
$env:VITE_DATA_MODE = 'live'
npm run dev -- --host localhost
```

Le proxy Vite transmet `/carte`, `/api`, `/health` et `/data` au port 8000. Utiliser `backend.app_frontend:app` pour disposer aussi des routes de carte et des documents statiques.

| Adresse locale | Usage |
|---|---|
| `http://localhost:5173` | Application |
| `http://127.0.0.1:8000/docs` | API interactive |
| `http://127.0.0.1:8000/health/live` | Processus joignable |
| `http://127.0.0.1:8000/health/ready` | État des ressources et services ; examiner les indicateurs retournés |

### 4. Choisir les services IA

| Configuration | Effet |
|---|---|
| `CHAT_REWRITE_ENABLED=false` | Réponses issues des outils et modèles de réponse ; réglage par défaut. |
| `LLM_PROVIDER=ollama` | Reformulation locale facultative. `.env.example` sélectionne `qwen3:8b` : installer ce modèle avec `ollama pull qwen3:8b`, ou configurer un autre modèle disponible. |
| `CHAT_REWRITE_ENABLED=true` | Active la reformulation vérifiée, selon le modèle et le budget temporel. |
| `GROQ_API_KEY` / `GEMINI_API_KEY` | Cloud facultatif ; réservé aux données autorisées à être transmises. |
| `STT_PROVIDER=faster_whisper` | Modèle `small`, CPU, `int8` par défaut. Le premier chargement peut télécharger le modèle. |
| `TTS_PROVIDER=edge_tts` | Service en ligne : le texte vocalisé quitte le poste. Le fournisseur `browser` dépend du navigateur et de ses voix. |
| `AFI_ADMIN_TOKEN` | Jeton staff des fonctions protégées ; accès refusé si non configuré. |

La dictée peut également dépendre des capacités du navigateur. Vérifier le fournisseur réellement utilisé avant de traiter un contenu sensible. Le projet complet n'est pas « 100 % hors ligne » avec sa configuration vocale par défaut.

## Tests

Depuis la racine, dans l'environnement du projet :

```powershell
# Lexique et suite synthétique autonome (aucun inventaire privé requis)
$env:DALILA_SKIP_ASR_WARMUP = '1'
.\.venv\Scripts\python.exe -m pytest backend/tests/test_tunisian_lexicon.py backend/tests/test_synthetic_demo.py -q

# Régressions métier (après seed_demo.py ou avec les données locales autorisées)
.\.venv\Scripts\python.exe -m pytest backend/tests/test_evaluation_guide.py backend/tests/test_off_topic_boundaries.py -q
```

Les suites couvrent les ambiguïtés, corrections de contraintes, limites du domaine, le tunisien, les contrats vocaux et les insights. Plusieurs suites étendues (`test_sales_discovery_analytics.py`, `test_constraint_refinements.py`, etc.) nécessitent la base et l'ontologie présentes dans `data/`.

```powershell
cd frontend
npm run build
npm audit
```

Les tests sur voix synthétique ou décodeur simulé ne mesurent pas l'exactitude sur des locuteurs tunisiens réels. La latence dépend du matériel, des modèles, de l'audio et de la charge ; aucun délai constant n'est garanti.

## Confidentialité et limites

- Les insights utilisent une base distincte (`data/client_insights.db`) : préférences structurées, identifiant pseudonyme de conversation, provenance et résultats saisis par le staff. Une conversation n'est pas une personne vérifiée.
- Désactiver le consentement exclut les nouveaux tours des insights ; cela ne supprime pas les observations antérieures. Une suppression staff est disponible. Les journaux opérationnels du chat sont séparés et demandent leur propre politique de conservation.
- Le score commercial est une **heuristique de qualification**, pas une probabilité de conversion ni une prévision de bénéfice. Le budget déclaré n'est pas du revenu.
- L'état conversationnel et certains caches sont en mémoire : un redémarrage peut les perdre. Une exploitation multi-instance demande une adaptation.
- Le dialecte, les correspondances phonétiques et les reformulations restent faillibles. Les termes ambigus demandent confirmation ; les diagnostics ASR ne sont pas des probabilités d'exactitude calibrées.
- Le support gestuel animé est expérimental ; il ne constitue pas une interprétation LSF certifiée.
- Avant un déploiement : revue des accès et données exposées, authentification adaptée, HTTPS, conservation des journaux, supervision et validation métier.

## Organisation du code

```text
backend/
├── app_frontend.py       # API de l'interface et routes de zones
├── main.py               # chat, voix, santé et fonctions staff
├── db/                   # import, seed synthétique, recherche et indexation
├── services/             # dialogue, outils, langue, voix, ontologie et insights
├── resources/            # lexique textuel et attributions
└── tests/                # régressions synthétiques et scénarios d'évaluation
frontend/src/
├── components/           # chat, carte et interface
├── services/             # accès API et choix live/mock
└── mocks/                # parcours de démonstration
```

## Données, licences et attributions

Le dépôt ne possède pas encore de licence générale pour le code. Les titulaires des droits doivent convenir d'une licence avant de présenter le projet comme un logiciel open source réutilisable. La visibilité publique ne remplace pas une licence.

Le lexique adapté de **Derja.Ninja**, `backend/resources/tunisian_lexicon.json`, relève de **CC BY-SA 4.0**. L'attribution, les sources par entrée et les transformations sont décrites dans [TUNISIAN_LEXICON_SOURCES.txt](backend/resources/TUNISIAN_LEXICON_SOURCES.txt). Cette licence de données ne vaut pas licence générale de l'application.

`PyMuPDF` a été retiré des dépendances par défaut de `backend/requirements.txt` (il reste strictement optionnel pour la rastérisation OCR hors ligne de PDF scannés, sous [AGPLv3 ou licence commerciale](https://pymupdf.io/licensing)). Les licences des autres dépendances restent applicables, notamment [edge-tts](https://github.com/rany2/edge-tts/blob/master/LICENSE). Les données métier, PDF, visuels et marques AFI / ESPRIT ont leurs propres droits et conditions d'utilisation.

## Projet complémentaire et contributions

[AFI-Pilot](https://github.com/rayanrejeb/afi-agentic) couvre la préparation, la passation et le suivi des marchés publics. Les deux applications sont indépendantes ; leurs bases et mécanismes d'accès ne sont pas interchangeables.

Les contributions doivent préciser le comportement attendu, les sources et les tests utiles. Ne joindre aucun secret, document interne, enregistrement vocal ou renseignement client dans une issue ou une pull request.
