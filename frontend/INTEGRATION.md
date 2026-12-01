# Dalila — Intégration front-end ↔ backend

État : **toutes les pages fonctionnent sur les données SQLite locales** (`data/afi.db` réel autorisé, ou jeu synthétique généré par `python -m backend.db.seed_demo`) et les services du backend FastAPI.

## 1. Lancer

```bash
# à la racine AFI_DALILA (une fois)
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt     # Windows ; .venv/bin/… sous Linux

# backend : entrée "frontend" = backend.main + routes zones en lecture seule
.venv/Scripts/python -m uvicorn backend.app_frontend:app --port 8000

# front
cd frontend && npm install && npm run dev        # http://localhost:5173
```

Prérequis données (non versionnées, `.gitignore`) : soit générer le jeu synthétique via `.venv/Scripts/python -m backend.db.seed_demo`, soit disposer des ressources autorisées (`data/afi.db`, `data/dalila_ontology.ttl`, `data/zone_cahiers_index.json`, `data/cahier_charges/*.pdf`) et de `.env` à la racine (dont `AFI_ADMIN_TOKEN` pour l'espace staff).

Le proxy Vite envoie `/carte`, `/api`, `/health` et `/data` vers `http://localhost:8000`.

## 2. Modes

| Mode | Activation | Usage |
|---|---|---|
| `live` (défaut) | rien | Backend réel. |
| `mock` | `frontend/.env.local` → `VITE_DATA_MODE=mock` | Démo hors ligne, données fictives de `src/mocks/` (badge « Données de démonstration »). |

Tous les appels passent par `src/services/api.js` ; aucun composant n'appelle `fetch()`.

## 3. Correspondance page → route

| Page / fonction | Appel `api.js` | Route | Fichier backend |
|---|---|---|---|
| Chat Dalila | `sendChat` | `POST /carte/chatbot` | `main.py` → `agent.handle_chat` |
| Avis utile / pas utile | `sendFeedback` | `POST /api/feedback` | `learning.record_feedback` |
| Dictée (repli si le navigateur n'a pas la reconnaissance vocale) | `transcribe` | `POST /api/voice/stt` | `voice.transcribe_audio` (faster-whisper) |
| Lecture vocale | `synthesize` | `POST /api/voice/tts` | `voice.synthesize_speech` (edge-tts, `ar-TN-ReemNeural` pour le tunisien) ; JSON `ok:false` → voix du navigateur |
| Pré-dossier PDF (Comparer) | `downloadDossier` | `POST /api/dossier/pdf` | `pdf_gen` |
| Accueil (chiffres, opportunités), Recherche | `searchZones`, `getGovernorates` | `GET /api/zones`, `GET /api/governorates` | **`app_frontend.py`** → `queries.search_lots` |
| Proximité | `searchZones({nearType, maxDistance})` | `GET /api/zones?near=port&max_distance_km=30` | **`app_frontend.py`** (distances réelles `zone_commodites`) |
| Explorateur | `getZone` | `GET /api/zones/{code_zone}` | **`app_frontend.py`** : tous les lots, contours `lots_kml`, services géolocalisés `zone_services` |
| Comparer | `compareZones` | `POST /api/zones/compare` `{ids}` | **`app_frontend.py`** → `queries.compare_zones` |
| PDF des cahiers des charges cités par l'agent | lien `[[PDF:/data/cahier_charges/…]]` | `GET /data/cahier_charges/{fichier}` | **`app_frontend.py`** (StaticFiles) |
| Espace agent : journal, annulation, cycle, questions mal comprises | `getAudit`, `rollback`, `runLearning`, `getUnrecognized` | `/api/learning/*` | `learning.py` — **jeton requis** |
| Espace agent : sources | `getSources` (public), `addSource`, `refreshSource` (jeton) | `/api/sources*` | `sources.py` |

### `backend/app_frontend.py`
Nouveau module : il **importe** l'`app` de `backend/main.py` et lui ajoute des routes en lecture seule. Aucun fichier backend existant n'est modifié ; `uvicorn backend.main:app` fonctionne toujours (sans ces routes). Il réutilise les fonctions déterministes de `backend/db/queries.py` : chaque chiffre vient de `afi.db`. L'identité des promoteurs (`LOT_PROMOTEUR`) n'est jamais renvoyée.

## 4. Points de contrat à connaître

- **Langue du chat** : le backend n'accepte que `auto|fr|en|ar|tn` (`main.py` `_VALID_CHAT_LANGS`, sinon 400). Le front envoie la langue de l'interface si elle est dans cette liste, sinon `auto`. Le backend détecte langue et écriture (arabizi → arabizi).
- **Balise LOT** : `agent.py` écrit `[[LOT:{lot_num}:Lot {lot_num} (…)]]` et `lot_num` peut contenir `:` (ex. `10:1`). Le parseur coupe donc sur `:Lot `. La zone d'un lot est la dernière balise `ZONE` du même message.
- **`contexte`** envoyé : `session_id` (mémoire multi-tours du backend), `page`, `zone`, `lot`, `property`.
- **Normalisation** (`normalizeZone`) : les GPS arrivent en chaînes → nombres ; `prix_m2_dt = 0` signifie « pas de prix publié » → affiché « Non disponible », jamais 0 DT ; `compare_zones.key_commodities` est converti en `commodities[]`.
- **Statuts de lot** : `disponible`, `enchere`, `reserve`, `vendu` (`queries._lot_status_label`).
- **Contours** : contour de lot = `lots_kml` réel (147/151 lots à THYNA, par ex.) ; contour de zone = enveloppe convexe des lots, affichée « Contour calculé à partir des lots ». Un lot sans contour affiche un avertissement et la vue de la zone.
- **Espace agent** : en-tête `X-AFI-Admin-Token`. Le jeton est saisi par l'agent et gardé dans `sessionStorage` (onglet), jamais compilé dans le bundle. 401/403 → retour au formulaire ; 503 → jeton non configuré sur le serveur.

## 5. Limites constatées (côté backend / données)

| Constat | Effet visible | Piste |
|---|---|---|
| `de`, `dz`, `ly`, `tr`, `es`, `it` | L'interface web propose `TN/FR/EN/AR` (repli EN sur contrôles non traduits) ; le backend détecte et gère les gabarits sur 10 langues/dialectes | Aligner les sélecteurs d'interface si besoin |
| `CHAT_REWRITE_ENABLED=false` (défaut) | Le chat répond de façon déterministe à partir des outils (rapide et sans appel LLM) | Passer `CHAT_REWRITE_ENABLED=true` avec Ollama / Groq / Gemini si souhaité |
| `zone_kml` vide | Pas de limite officielle de zone, seulement l'enveloppe des lots | Importer les KML de zones |
| Aucune vidéo aérienne | Mode « vidéo » seulement via un MP4 chargé localement | Champ `video` déjà prévu dans `GET /api/zones/{id}` |
| Certaines zones ont `prixunitaire = 0` (ex. Gabès) | « Prix : Non disponible » | Compléter la donnée |
| STT faster-whisper | Le premier appel télécharge le modèle `small` (lent) ; la dictée utilise d'abord la reconnaissance du navigateur | Pré-télécharger le modèle |
| Pas d'authentification visiteur / promoteur | Suivi des demandes du promoteur (UC 10) non disponible | Hors périmètre actuel |
