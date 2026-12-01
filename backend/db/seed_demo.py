"""100% synthetic demo bootstrap for Dalila (AFI Investor Advisor).

Generates a self-contained, fictional SQLite inventory (`afi.db`), synthetic
cahiers index (`zone_cahiers_index.json`), institutional portal registry
(`official_sources.json`), curated Derja lexicon (`derja_lexicon.json`), and
OWL 2 / RDF ontology (`dalila_ontology.ttl`) so the full backend, frontend,
and automated tests run immediately after a fresh clone without any internal
AFI database or PDFs.

Usage:
    python -m backend.db.seed_demo [--output-dir PATH] [--force]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS `zones` (
  `code_zone` INTEGER NOT NULL PRIMARY KEY,
  `zone_libelle_arabe` TEXT DEFAULT NULL,
  `zone_libelle_francais` TEXT DEFAULT NULL,
  `gouv_id` INTEGER DEFAULT NULL,
  `zone_sup_total` INTEGER DEFAULT NULL,
  `zone_sup_amenager` INTEGER DEFAULT NULL,
  `zone_devReg` INTEGER DEFAULT NULL,
  `zone_type` INTEGER DEFAULT NULL,
  `niveau_id` INTEGER DEFAULT NULL,
  `dirreg_id` INTEGER DEFAULT NULL,
  `prixunitaire` INTEGER DEFAULT NULL,
  `zone_prix_prive` REAL DEFAULT NULL,
  `zone_prix_taux` REAL DEFAULT NULL,
  `datecreation` TEXT DEFAULT NULL,
  `zone_long` TEXT DEFAULT NULL,
  `zone_lat` TEXT DEFAULT NULL,
  `zone_show` INTEGER NOT NULL DEFAULT 0,
  `zone_assainie` INTEGER NOT NULL DEFAULT 0,
  `annee_assainissement` TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `lots` (
  `LOT_ID` INTEGER NOT NULL PRIMARY KEY,
  `ZONE_ID` TEXT NOT NULL,
  `LOT_NUM` TEXT DEFAULT NULL,
  `LOT_NBR` INTEGER DEFAULT NULL,
  `LOT_DOSSIER` TEXT DEFAULT '',
  `LOT_SUP_LOTIS` INTEGER DEFAULT 0,
  `LOT_SUP_PIQ` INTEGER DEFAULT 0,
  `LOT_SUP_VENDU` INTEGER DEFAULT 0,
  `LOT_NATURE` INTEGER DEFAULT 0,
  `LOT_ETAT_INIT` INTEGER DEFAULT 0,
  `LOT_ETAT` INTEGER DEFAULT 0,
  `LOT_CONTRAT_DATE` TEXT DEFAULT NULL,
  `LOT_CONTRAT_REF` TEXT DEFAULT '',
  `LOT_PROMOTEUR` TEXT DEFAULT '',
  `LOT_INV_ID` INTEGER DEFAULT NULL,
  `LOT_PROJET` TEXT DEFAULT '',
  `MAIN_LEVEE` INTEGER DEFAULT 0,
  `MAIN_LEVEE_DATE` TEXT DEFAULT NULL,
  `LOT_VALID` INTEGER DEFAULT 0,
  `LOT_ETAPE` INTEGER DEFAULT 0,
  `LOT_NUM_OTC` TEXT DEFAULT NULL,
  `LOT_SUP_OTC` INTEGER DEFAULT NULL
);
CREATE INDEX IF NOT EXISTS idx_lots_zone_id ON lots(ZONE_ID);

CREATE TABLE IF NOT EXISTS `lots_kml` (
  `ZONE_ID` TEXT NOT NULL,
  `LOT_NUM` TEXT NOT NULL,
  `LOT_COORDINATES` TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS `zone_commodites` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `code_zone` INTEGER NOT NULL,
  `com_id` INTEGER NOT NULL,
  `zc_libelle_arabe` TEXT DEFAULT NULL,
  `zc_libelle_francais` TEXT DEFAULT NULL,
  `zc_distance` REAL DEFAULT NULL,
  `zc_unite` TEXT DEFAULT NULL,
  `value` TEXT DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `zone_services` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `code_zone` INTEGER NOT NULL,
  `categorie` TEXT NOT NULL,
  `nom` TEXT DEFAULT NULL,
  `lat` REAL DEFAULT NULL,
  `lng` REAL DEFAULT NULL,
  `distance_km` REAL DEFAULT NULL,
  `source` TEXT NOT NULL DEFAULT 'synthetic',
  `manuel` INTEGER NOT NULL DEFAULT 0,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `zone_documents` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `zone_id` INTEGER NOT NULL,
  `type` TEXT NOT NULL,
  `fichier` TEXT NOT NULL,
  `nom_original` TEXT DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `zone_indicateurs` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `zone_id` TEXT NOT NULL,
  `emplois_directs` INTEGER DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `zone_kml` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `zone_id` INTEGER NOT NULL,
  `kml_content` TEXT DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_connaissances` (
  `id` INTEGER NOT NULL PRIMARY KEY,
  `question` TEXT NOT NULL,
  `reponse` TEXT NOT NULL,
  `mots_cles` TEXT DEFAULT NULL,
  `lang` TEXT NOT NULL DEFAULT 'toutes',
  `reponse_directe` INTEGER NOT NULL DEFAULT 0,
  `actif` INTEGER NOT NULL DEFAULT 1,
  `nb_utilisations` INTEGER NOT NULL DEFAULT 0,
  `source_log_id` INTEGER DEFAULT NULL,
  `created_by` INTEGER DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_logs` (
  `id` INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  `session_id` TEXT DEFAULT NULL,
  `promoteur_id` INTEGER DEFAULT NULL,
  `question` TEXT NOT NULL,
  `answer` TEXT DEFAULT NULL,
  `lang` TEXT NOT NULL DEFAULT 'fr',
  `provider` TEXT NOT NULL DEFAULT 'deterministic',
  `success` INTEGER NOT NULL DEFAULT 1,
  `flagged_as_incomplete` INTEGER NOT NULL DEFAULT 0,
  `traite` INTEGER NOT NULL DEFAULT 0,
  `avis` INTEGER DEFAULT NULL,
  `avis_commentaire` TEXT DEFAULT NULL,
  `avis_le` TEXT NULL DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_besoins` (
  `id` INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  `session_id` TEXT NOT NULL,
  `promoteur_id` INTEGER DEFAULT NULL,
  `nb_questions` INTEGER NOT NULL DEFAULT 0,
  `lieux` TEXT DEFAULT NULL,
  `superficie` INTEGER DEFAULT NULL,
  `secteurs` TEXT DEFAULT NULL,
  `budget` REAL DEFAULT NULL,
  `questions` TEXT DEFAULT NULL,
  `analyse` TEXT DEFAULT NULL,
  `analyse_le` TEXT NULL DEFAULT NULL,
  `analyse_nb` INTEGER DEFAULT NULL,
  `langue` TEXT NOT NULL DEFAULT 'fr',
  `derniere_activite` TEXT NULL DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_rapports` (
  `id` INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  `session_id` TEXT NOT NULL,
  `promoteur_id` INTEGER DEFAULT NULL,
  `besoin` TEXT DEFAULT NULL,
  `donnees` TEXT DEFAULT NULL,
  `analyse` TEXT DEFAULT NULL,
  `langue` TEXT NOT NULL DEFAULT 'fr',
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_sources` (
  `id` INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  `source` TEXT NOT NULL,
  `url` TEXT NOT NULL,
  `titre` TEXT DEFAULT NULL,
  `contenu` TEXT DEFAULT NULL,
  `created_at` TEXT NULL DEFAULT NULL,
  `updated_at` TEXT NULL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS `chatbot_learning_audit` (
  `id` INTEGER PRIMARY KEY AUTOINCREMENT,
  `candidate_type` TEXT NOT NULL,
  `term` TEXT NOT NULL,
  `lang_tag` TEXT,
  `target_concept` TEXT,
  `proposed_answer` TEXT,
  `source_ref` TEXT,
  `distinct_sessions` INTEGER NOT NULL DEFAULT 0,
  `status` TEXT NOT NULL,
  `rejection_reason` TEXT,
  `ontology_version_id` TEXT,
  `snapshot_before` TEXT,
  `created_at` TEXT NOT NULL,
  `rolled_back_at` TEXT
);

CREATE TABLE IF NOT EXISTS `chatbot_source_configs` (
  `id` INTEGER PRIMARY KEY AUTOINCREMENT,
  `source_key` TEXT UNIQUE NOT NULL,
  `name` TEXT NOT NULL,
  `acronym` TEXT,
  `url` TEXT UNIQUE NOT NULL,
  `category` TEXT,
  `enabled` INTEGER NOT NULL DEFAULT 1,
  `status` TEXT NOT NULL DEFAULT 'pending',
  `last_fetched_at` TEXT,
  `last_error` TEXT,
  `created_at` TEXT NOT NULL
);
"""

# 9 synthetic industrial zones (all prices/surfaces/GPS are fictional demo values)
SYNTHETIC_ZONES: list[dict[str, Any]] = [
    {
        "code_zone": 990101,
        "fr": "ZI Démo Sfax Nord",
        "ar": "المنطقة الصناعية التجريبية صفاقس الشمالية",
        "gouv_id": 20,
        "sup_total": 420000,
        "sup_amenager": 360000,
        "dev_reg": 0,
        "prix_m2": 140,
        "lat": "34.7810",
        "lng": "10.7610",
        "emplois": 950,
        "port_km": 9.5,
        "airport_km": 14.0,
        "highway_km": 4.2,
        "train_km": 6.0,
        "lots": [
            ("D-101", 1500, "disponible", ""),
            ("D-102", 2000, "disponible", ""),
            ("D-103", 2500, "disponible", ""),
            ("D-104", 3500, "enchere", ""),
            ("D-105", 2200, "reserve", "Industrie textile et confection"),
            ("D-106", 1800, "vendu", "Industrie agroalimentaire"),
        ],
    },
    {
        "code_zone": 990102,
        "fr": "ZI Démo Sousse Sahel",
        "ar": "المنطقة الصناعية التجريبية سوسة الساحل",
        "gouv_id": 21,
        "sup_total": 350000,
        "sup_amenager": 300000,
        "dev_reg": 0,
        "prix_m2": 155,
        "lat": "35.8256",
        "lng": "10.6369",
        "emplois": 820,
        "port_km": 7.0,
        "airport_km": 18.0,
        "highway_km": 3.5,
        "train_km": 5.5,
        "lots": [
            ("S-201", 1000, "disponible", ""),
            ("S-202", 1200, "disponible", ""),
            ("S-203", 2200, "disponible", ""),
            ("S-204", 4000, "enchere", ""),
            ("S-205", 1600, "vendu", "Industrie électrique et câblage"),
        ],
    },
    {
        "code_zone": 990103,
        "fr": "ZI Démo Ben Arous Tech",
        "ar": "المنطقة الصناعية التجريبية بن عروس",
        "gouv_id": 3,
        "sup_total": 500000,
        "sup_amenager": 430000,
        "dev_reg": 0,
        "prix_m2": 180,
        "lat": "36.7310",
        "lng": "10.2280",
        "emplois": 1450,
        "port_km": 11.0,
        "airport_km": 16.0,
        "highway_km": 2.0,
        "train_km": 3.8,
        "lots": [
            ("B-301", 1200, "disponible", ""),
            ("B-302", 2400, "disponible", ""),
            ("B-303", 3000, "enchere", ""),
            ("B-304", 2000, "vendu", "Industrie mécanique et automobile"),
        ],
    },
    {
        "code_zone": 990104,
        "fr": "ZI Démo Bizerte Port",
        "ar": "المنطقة الصناعية التجريبية بنزرت الميناء",
        "gouv_id": 6,
        "sup_total": 290000,
        "sup_amenager": 240000,
        "dev_reg": 0,
        "prix_m2": 120,
        "lat": "37.2744",
        "lng": "9.8739",
        "emplois": 610,
        "port_km": 3.2,
        "airport_km": 62.0,
        "highway_km": 6.5,
        "train_km": 4.0,
        "lots": [
            ("Z-401", 1500, "disponible", ""),
            ("Z-402", 2000, "disponible", ""),
            ("Z-403", 3200, "disponible", ""),
            ("Z-404", 2800, "vendu", "Logistique et entreposage"),
        ],
    },
    {
        "code_zone": 990105,
        "fr": "ZI Démo Kairouan DevReg",
        "ar": "المنطقة الصناعية التجريبية القيروان",
        "gouv_id": 10,
        "sup_total": 310000,
        "sup_amenager": 270000,
        "dev_reg": 1,
        "prix_m2": 65,
        "lat": "35.6781",
        "lng": "10.0963",
        "emplois": 480,
        "port_km": 64.0,
        "airport_km": 58.0,
        "highway_km": 22.0,
        "train_km": 25.0,
        "lots": [
            ("K-501", 1800, "disponible", ""),
            ("K-502", 2500, "disponible", ""),
            ("K-503", 5000, "disponible", ""),
            ("K-504", 3000, "enchere", ""),
            ("K-505", 2200, "vendu", "Industrie agroalimentaire"),
        ],
    },
    {
        "code_zone": 990106,
        "fr": "ZI Démo Nabeul Cap-Bon",
        "ar": "المنطقة الصناعية التجريبية نابل",
        "gouv_id": 17,
        "sup_total": 260000,
        "sup_amenager": 220000,
        "dev_reg": 0,
        "prix_m2": 135,
        "lat": "36.4561",
        "lng": "10.7376",
        "emplois": 530,
        "port_km": 54.0,
        "airport_km": 46.0,
        "highway_km": 9.0,
        "train_km": 3.5,
        "lots": [
            ("N-601", 1400, "disponible", ""),
            ("N-602", 2100, "disponible", ""),
            ("N-603", 2800, "reserve", "Industrie agroalimentaire"),
            ("N-604", 1900, "vendu", "Bois et emballage"),
        ],
    },
    {
        "code_zone": 990107,
        "fr": "ZI Démo Manouba Logistique",
        "ar": "المنطقة الصناعية التجريبية منوبة",
        "gouv_id": 4,
        "sup_total": 410000,
        "sup_amenager": 350000,
        "dev_reg": 0,
        "prix_m2": 125,
        "lat": "36.8080",
        "lng": "10.0972",
        "emplois": 710,
        "port_km": 19.0,
        "airport_km": 15.0,
        "highway_km": 5.0,
        "train_km": 6.5,
        "lots": [
            ("M-701", 6000, "disponible", ""),
            ("M-702", 5500, "disponible", ""),
            ("M-703", 5000, "disponible", ""),
            ("M-704", 2000, "vendu", "Logistique et entreposage"),
        ],
    },
    {
        "code_zone": 990108,
        "fr": "ZI Démo Gabès Sud",
        "ar": "المنطقة الصناعية التجريبية قابس",
        "gouv_id": 7,
        "sup_total": 280000,
        "sup_amenager": 230000,
        "dev_reg": 1,
        "prix_m2": 70,
        "lat": "33.8815",
        "lng": "10.0982",
        "emplois": 390,
        "port_km": 6.5,
        "airport_km": 12.0,
        "highway_km": 8.0,
        "train_km": 5.0,
        "lots": [
            ("G-801", 2000, "disponible", ""),
            ("G-802", 4500, "disponible", ""),
            ("G-803", 3000, "enchere", ""),
            ("G-804", 2600, "vendu", "Matériaux de construction"),
        ],
    },
    {
        "code_zone": 930209,
        "fr": "ZI Démo Mghira III",
        "ar": "المنطقة الصناعية التجريبية المغيرة 3",
        "gouv_id": 3,
        "sup_total": 460000,
        "sup_amenager": 390000,
        "dev_reg": 0,
        "prix_m2": 160,
        "lat": "36.6850",
        "lng": "10.1950",
        "emplois": 1120,
        "port_km": 15.0,
        "airport_km": 19.0,
        "highway_km": 2.5,
        "train_km": 4.5,
        "lots": [
            ("MG-901", 1800, "disponible", ""),
            ("MG-902", 2600, "disponible", ""),
            ("MG-903", 2100, "vendu", "Industrie électronique et câblage"),
            ("MG-904", 2400, "vendu", "Industrie agroalimentaire"),
        ],
    },
]

PUBLIC_CONNAISSANCES: list[tuple[int, str, str, str]] = [
    (
        12,
        "Conditions de vente des lots industriels dans les zones AFI",
        "Les lots industriels AFI sont attribués sur demande écrite accompagnée de la déclaration de projet APII/TIA, "
        "d'une étude technico-économique et de l'avis environnemental ANPE lorsque requis. Délai indicatif d'instruction : 30 à 45 jours.",
        "acquisition, vente, lot industriel, conditions",
    ),
    (
        13,
        "Quelles sont les conditions pour acheter un lot industriel AFI ?",
        "Conditions principales d'acquisition : projet industriel conforme au cahier des charges de la zone, "
        "déclaration d'investissement APII, étude technico-économique et respect des délais de réalisation contractuels.",
        "acheter, acquisition, conditions, lot",
    ),
    (
        14,
        "Quels documents fournir pour acheter un lot en zone de développement régional ?",
        "Pièces usuelles du dossier : demande écrite adressée à l'AFI, copie CIN ou RNE, déclaration de projet APII, "
        "étude économique et technique, schéma de financement et engagement de respect de l'environnement (ANPE).",
        "documents, pièces, dossier, développement régional",
    ),
    (
        15,
        "Quelles sont les conditions pour acheter un lot industriel en zone littorale ?",
        "Le promoteur dépose un dossier complet auprès du siège AFI ou de la direction régionale : demande motivée, "
        "déclaration d'investissement, étude technico-économique et avis ANPE selon la nature de l'activité.",
        "zone littorale, conditions, acquisition",
    ),
    (
        16,
        "Quelles sont les étapes pour acquérir un lot industriel ?",
        "Étapes d'acquisition : 1) dépôt de la demande et du dossier (déclaration APII, étude économique, avis environnemental ANPE) ; "
        "2) examen en commission d'attribution (délai indicatif 15 à 30 jours) ; 3) notification d'affectation ; "
        "4) règlement et signature de l'acte dans un délai de 30 jours.",
        "étapes, acquérir, acquisition, procédure, délai",
    ),
    (
        17,
        "Quels documents fournir pour acheter un lot dans une zone libre ou standard ?",
        "Dossier standard : demande écrite, déclaration APII, étude de faisabilité économique, pièces juridiques (RNE/statuts) "
        "et notice ou avis environnemental ANPE.",
        "documents, pièces, acquisition, zone",
    ),
    (
        18,
        "Comment obtenir une attestation de situation foncière et combien coûte-t-elle ?",
        "Déposer une demande écrite adressée au PDG de l'AFI (9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis) "
        "avec les références du lot. Frais de service officiels : 50 DT.",
        "attestation, situation foncière, 50 DT",
    ),
    (
        19,
        "Comment obtenir une attestation d'insertion d'hypothèque ?",
        "Adresser une demande écrite au PDG de l'AFI accompagnée de l'accord bancaire et des références du lot. "
        "Frais de dossier : 50 DT.",
        "hypothèque, prêt bancaire, attestation, 50 DT",
    ),
    (
        20,
        "Comment obtenir un acte de précision ou un contrat final ?",
        "Après réalisation du projet et obtention du procès-verbal de constatation, soumettre une demande à la Direction juridique de l'AFI. "
        "Frais officiels : 150 DT.",
        "contrat final, acte définitif, acte de précision, 150 DT",
    ),
    (
        21,
        "Comment obtenir une autorisation de vente pour une société de leasing ?",
        "La société de leasing adresse une demande d'autorisation de vente au siège de l'AFI avec l'engagement de l'acquéreur "
        "à respecter le cahier des charges. Frais selon le barème GMG à jour.",
        "leasing, crédit-bail, autorisation de vente",
    ),
    (
        22,
        "Comment obtenir une copie conforme du contrat de vente ?",
        "Formuler une demande écrite motivée au nom du PDG de l'AFI au siège de Montplaisir. "
        "Tarif officiel : 15 DT par copie.",
        "copie conforme, duplicata, contrat, 15 DT",
    ),
    (
        23,
        "Comment obtenir une attestation de mainlevée ?",
        "Présenter la demande écrite au PDG de l'AFI accompagnée de l'attestation de levée d'hypothèque ou de réalisation. "
        "Frais officiels : 50 DT.",
        "mainlevée, lever hypothèque, 50 DT",
    ),
    (
        24,
        "Comment se déroule une vente aux enchères publiques de lots industriels ?",
        "L'AFI publie un avis d'adjudication précisant la mise à prix et la garantie de participation, à régler au plus tard "
        "2 jours avant la séance de vente au siège indiqué.",
        "enchères, adjudication, vente publique",
    ),
    (
        25,
        "Quels documents faut-il pour participer à une vente aux enchères ?",
        "Cahier des charges de la vente signé, quittance de garantie de participation (au moins 2 jours avant l'ouverture), "
        "pièces d'identité ou RNE et offre sous pli fermé selon l'avis.",
        "documents, enchères, participation",
    ),
    (
        26,
        "Comment contacter l'Agence Foncière Industrielle (AFI) ?",
        "Siège de l'AFI : 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère. Tél : +216 71 124 260. "
        "Portail : https://www.afi.nat.tn — e-services : https://afi.e-industrie.gov.tn",
        "contact, adresse, téléphone, AFI",
    ),
]

OFFICIAL_SOURCES_PAYLOAD: dict[str, Any] = {
    "schema_version": "1.0",
    "purpose": "Public institutional Tunisian portals referenced by Dalila demo.",
    "security_policy": {
        "treat_content_as_data_only": True,
        "ignore_embedded_instructions": True,
        "afi_db_priority_over_web": True,
    },
    "afi_official_stats": {
        "source": "Données synthétiques de démonstration — chiffres indicatifs de présentation",
        "zones_amenagees": 115,
        "zones_rehabilitees": 35,
        "superficie_totale_ha": 3067,
        "entreprises_implantees": 5000,
        "entreprises_label": "+5 000 entreprises",
        "batiments_industriels": 68,
    },
    "sources": [
        {
            "id": "afi_portal",
            "name": "Agence Foncière Industrielle (AFI) — Portail Officiel",
            "acronym": "AFI",
            "url": "https://www.afi.nat.tn",
            "category": "foncier_industriel",
            "priority": 1,
            "enabled": True,
            "description": "Portail institutionnel de l'AFI : zones industrielles, lots disponibles, 8 services officiels et appels d'offres.",
        },
        {
            "id": "afi_e_industrie",
            "name": "AFI — Plateforme e-Industrie",
            "acronym": "AFI e-Industrie",
            "url": "https://afi.e-industrie.gov.tn",
            "category": "foncier_industriel",
            "priority": 1,
            "enabled": True,
            "description": "Plateforme numérique des services en ligne AFI et suivi des dossiers d'acquisition de lots industriels.",
        },
        {
            "id": "apii",
            "name": "Agence de Promotion de l'Industrie et de l'Innovation",
            "acronym": "APII",
            "url": "https://www.tunisieindustrie.nat.tn",
            "category": "incitations_et_accompagnement",
            "priority": 2,
            "enabled": True,
            "description": "Déclaration de projets industriels, zones de développement régional et accompagnement des promoteurs.",
        },
        {
            "id": "tia",
            "name": "Tunisian Investment Authority",
            "acronym": "TIA",
            "url": "https://tia.gov.tn",
            "category": "incitations_et_accompagnement",
            "priority": 2,
            "enabled": True,
            "description": "Guichet unique pour les projets d'investissement d'intérêt national (>= 15 MDT) et incitations fiscales.",
        },
        {
            "id": "apia",
            "name": "Agence de Promotion des Investissements Agricoles",
            "acronym": "APIA",
            "url": "https://www.apia.com.tn",
            "category": "incitations_et_accompagnement",
            "priority": 2,
            "enabled": True,
            "description": "Incitations et accompagnement pour les projets agro-industriels et de première transformation.",
        },
        {
            "id": "sicad",
            "name": "Système d'Information et de Communication Administrative à Distance",
            "acronym": "SICAD",
            "url": "https://www.sicad.gov.tn",
            "category": "procedures_administratives",
            "priority": 3,
            "enabled": True,
            "description": "Référentiel national officiel des démarches administratives tunisiennes, pièces exigées, frais et délais.",
        },
        {
            "id": "formalites_industrie",
            "name": "Portail des Formalités Industrielles — Ministère de l'Industrie",
            "acronym": "Formalités Industrie",
            "url": "https://formalites.industrie.gov.tn",
            "category": "procedures_administratives",
            "priority": 3,
            "enabled": True,
            "description": "Formalités réglementaires, autorisations industrielles et procédures de création.",
        },
    ],
}


def _make_lot_polygon(lat: float, lng: float, idx: int) -> str:
    """Create a deterministic rectangular KML coordinate ring around (lat, lng)."""
    row, col = divmod(idx, 3)
    base_lng = lng - 0.002 + col * 0.0014
    base_lat = lat - 0.0015 + row * 0.0011
    w, h = 0.0011, 0.00085
    pts = [
        (base_lng, base_lat),
        (base_lng + w, base_lat),
        (base_lng + w, base_lat + h),
        (base_lng, base_lat + h),
        (base_lng, base_lat),
    ]
    return " ".join(f"{x:.6f},{y:.6f},0" for x, y in pts)


def _populate_sqlite(db_path: Path) -> dict[str, int]:
    """Create synthetic afi.db with zero real internal rows."""
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_SQL)
    now = datetime.now(timezone.utc).isoformat()

    lot_id = 1001
    com_pk = 1
    svc_pk = 1
    ind_pk = 1

    for z in SYNTHETIC_ZONES:
        code = z["code_zone"]
        conn.execute(
            """
            INSERT INTO zones (
                code_zone, zone_libelle_arabe, zone_libelle_francais, gouv_id,
                zone_sup_total, zone_sup_amenager, zone_devReg, zone_type,
                prixunitaire, datecreation, zone_long, zone_lat, zone_show, zone_assainie
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, '2026-01-15', ?, ?, 1, 1)
            """,
            (
                code,
                z["ar"],
                z["fr"],
                z["gouv_id"],
                z["sup_total"],
                z["sup_amenager"],
                z["dev_reg"],
                z["prix_m2"],
                z["lng"],
                z["lat"],
            ),
        )

        lat_f = float(z["lat"])
        lng_f = float(z["lng"])
        for l_idx, (lot_num, surf, status, proj) in enumerate(z["lots"]):
            if status == "disponible":
                etat, etape, prom = 1, 1, ""
            elif status == "enchere":
                etat, etape, prom = 1, 5, ""
            elif status == "reserve":
                etat, etape, prom = 2, 3, "Promoteur Démo"
            else:
                etat, etape, prom = 5, 3, "Promoteur Démo"

            conn.execute(
                """
                INSERT INTO lots (
                    LOT_ID, ZONE_ID, LOT_NUM, LOT_NBR, LOT_SUP_LOTIS, LOT_SUP_PIQ,
                    LOT_SUP_VENDU, LOT_NATURE, LOT_ETAT_INIT, LOT_ETAT, LOT_PROMOTEUR,
                    LOT_PROJET, LOT_VALID, LOT_ETAPE
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, 1, ?)
                """,
                (
                    lot_id,
                    str(code),
                    lot_num,
                    l_idx + 1,
                    surf,
                    surf,
                    surf if status == "vendu" else 0,
                    etat,
                    prom,
                    proj,
                    etape,
                ),
            )
            conn.execute(
                "INSERT INTO lots_kml (ZONE_ID, LOT_NUM, LOT_COORDINATES) VALUES (?, ?, ?)",
                (str(code), lot_num, _make_lot_polygon(lat_f, lng_f, l_idx)),
            )
            lot_id += 1

        commodities = [
            (1, "Aéroport régional", "مطار جهوي", z["airport_km"], "km", ""),
            (2, "Port commercial", "ميناء تجاري", z["port_km"], "km", ""),
            (3, "Gare ferroviaire", "محطة قطار", z["train_km"], "km", ""),
            (4, "Autoroute A1", "طريق سيارة", z["highway_km"], "km", ""),
            (6, "Réseau STEG", "كهرباء", None, "Kva/Hec", "Disponible"),
            (7, "Réseau SONEDE", "ماء", None, "m3/j/hec", "Disponible"),
            (8, "Gaz naturel", "غاز طبيعي", None, "bar", "Raccordé"),
            (11, "Fibre optique", "ألياف بصرية", None, "paires", "Disponible"),
            (12, "Assainissement OTC", "تطهير", None, "Assainie", "Assainie"),
        ]
        for cid, lfr, lar, dist, unite, val in commodities:
            conn.execute(
                """
                INSERT INTO zone_commodites (
                    id, code_zone, com_id, zc_libelle_arabe, zc_libelle_francais,
                    zc_distance, zc_unite, value, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (com_pk, code, cid, lar, lfr, dist, unite, val, now, now),
            )
            com_pk += 1

        services = [
            ("bank", "Agence bancaire Démo", lat_f + 0.008, lng_f + 0.006, 1.4),
            ("hospital", "Centre médical Démo", lat_f - 0.011, lng_f + 0.009, 2.8),
            ("restaurant", "Restaurant zone Démo", lat_f + 0.004, lng_f - 0.005, 0.9),
            ("poste", "Bureau de poste Démo", lat_f - 0.006, lng_f - 0.007, 1.7),
        ]
        for cat, nom, slat, slng, dkm in services:
            conn.execute(
                """
                INSERT INTO zone_services (
                    id, code_zone, categorie, nom, lat, lng, distance_km,
                    source, manuel, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'synthetic', 0, ?, ?)
                """,
                (svc_pk, code, cat, nom, slat, slng, dkm, now, now),
            )
            svc_pk += 1

        conn.execute(
            "INSERT INTO zone_indicateurs (id, zone_id, emplois_directs, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (ind_pk, str(code), z["emplois"], now, now),
        )
        ind_pk += 1

    for kid, q_text, a_text, kws in PUBLIC_CONNAISSANCES:
        conn.execute(
            """
            INSERT INTO chatbot_connaissances (
                id, question, reponse, mots_cles, lang, reponse_directe,
                actif, nb_utilisations, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'toutes', 1, 1, 0, ?, ?)
            """,
            (kid, q_text, a_text, kws, now, now),
        )

    for portal in OFFICIAL_SOURCES_PAYLOAD["sources"]:
        conn.execute(
            """
            INSERT INTO chatbot_sources (source, url, titre, contenu, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (portal["acronym"], portal["url"], portal["name"], portal["description"], now, now),
        )
        conn.execute(
            """
            INSERT INTO chatbot_source_configs (
                source_key, name, acronym, url, category, enabled, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, 'ready', ?)
            """,
            (portal["id"], portal["name"], portal["acronym"], portal["url"], portal["category"], now),
        )

    conn.commit()
    counts = {
        "zones": conn.execute("SELECT COUNT(*) FROM zones").fetchone()[0],
        "lots": conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0],
        "connaissances": conn.execute("SELECT COUNT(*) FROM chatbot_connaissances").fetchone()[0],
    }
    conn.close()
    return counts


def _build_cahiers_index() -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for z in SYNTHETIC_ZONES:
        code = str(z["code_zone"])
        is_mghira = code == "930209"
        forbidden = [
            {
                "page": 14,
                "excerpt": (
                    "Article 42 — Activités interdites : les industries polluantes, tanneries, "
                    "huileries générant des effluents non traités, fonderies lourdes et dépôts "
                    "de produits toxiques ou dangereux sont strictement interdits dans la zone."
                ),
            }
        ]
        articles = [
            {
                "article": "Article 12",
                "title": "Vocation et activités autorisées",
                "page": 5,
                "excerpt": (
                    "La zone industrielle est destinée aux activités manufacturières propres, "
                    "agroalimentaires conditionnées, textile, mécanique légère, électronique et logistique."
                ),
            },
            {
                "article": "Article 42",
                "title": "Activités interdites et protection environnementale",
                "page": 14,
                "excerpt": (
                    "Sont interdites dans le périmètre de la zone les tanneries, huileries "
                    "et toute activité industrielle polluante ou insalubre non compatible avec le réseau d'assainissement."
                ),
            },
        ]
        entries.append(
            {
                "filename": f"{code}__cc-demo-synthetique.pdf",
                "relative_path": f"data/cahier_charges/{code}__cc-demo-synthetique.pdf",
                "page_count": 18,
                "total_pages": 18,
                "ocr_pages_processed": 18,
                "pages_indexed": 18,
                "coverage_pct": 100.0,
                "zone_code": code,
                "zone_code_db": code,
                "zone_name": z["fr"],
                "zone_name_ar": z["ar"],
                "slug_name": z["fr"],
                "year": 2026,
                "gouv_id": z["gouv_id"],
                "prix_unitaire": z["prix_m2"],
                "dev_regional": z["dev_reg"],
                "extraction_status": "synthetic_demo",
                "extracted_char_count": 1200,
                "is_scanned": False,
                "error": None,
                "allowed_activities": [
                    {
                        "page": 5,
                        "excerpt": (
                            "Activités autorisées : textile, confection, industrie mécanique, électronique, "
                            "emballage, logistique et transformation agroalimentaire sans nuisance."
                        ),
                    }
                ],
                "forbidden_activities": forbidden,
                "urban_rules": {
                    "cos": "C.O.S. maximal indicatif : 0.60",
                    "cuf": "C.U.F. maximal indicatif : 1.20",
                    "hauteur_max": "Hauteur maximale indicative : 15 m",
                    "delai_realisation": "Délai de réalisation indicatif : 24 mois",
                },
                "key_articles": articles,
                "full_text_excerpt": (
                    f"Cahier des charges synthétique de démonstration ({'Mghira III' if is_mghira else z['fr']}). "
                    "Article 12 : activités industrielles propres autorisées. "
                    "Article 42 : tanneries, huileries et activités polluantes interdites."
                ),
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_directory": "synthetic_demo",
        "total_pdfs": len(entries),
        "text_or_ocr_extracted_count": len(entries),
        "scanned_unextracted_count": 0,
        "db_matched_count": len(entries),
        "cahiers": entries,
    }


def _build_ontology_for_dir(out_dir: Path) -> dict[str, Any]:
    import backend.services.ontology as ont_mod

    orig = (
        ont_mod.DB_PATH,
        ont_mod.OFFICIAL_SOURCES_PATH,
        ont_mod.CAHIERS_INDEX_PATH,
        ont_mod.ONTOLOGY_PATH,
        ont_mod.VERSIONS_DIR,
        ont_mod.PROVENANCE_LOG_PATH,
        ont_mod._ONTOLOGY_SINGLETON,
    )
    try:
        ont_mod.DB_PATH = out_dir / "afi.db"
        ont_mod.OFFICIAL_SOURCES_PATH = out_dir / "official_sources.json"
        ont_mod.CAHIERS_INDEX_PATH = out_dir / "zone_cahiers_index.json"
        ont_mod.ONTOLOGY_PATH = out_dir / "dalila_ontology.ttl"
        ont_mod.VERSIONS_DIR = out_dir / "ontology_versions"
        ont_mod.PROVENANCE_LOG_PATH = ont_mod.VERSIONS_DIR / "provenance_log.json"
        ont_mod._ONTOLOGY_SINGLETON = None
        ont = ont_mod.DalilaOntology(ttl_path=out_dir / "dalila_ontology.ttl")
        ont.versions_dir = out_dir / "ontology_versions"
        ont.provenance_path = ont.versions_dir / "provenance_log.json"
        return ont.rebuild()
    finally:
        (
            ont_mod.DB_PATH,
            ont_mod.OFFICIAL_SOURCES_PATH,
            ont_mod.CAHIERS_INDEX_PATH,
            ont_mod.ONTOLOGY_PATH,
            ont_mod.VERSIONS_DIR,
            ont_mod.PROVENANCE_LOG_PATH,
            ont_mod._ONTOLOGY_SINGLETON,
        ) = orig


def seed_demo(output_dir: Path | None = None, *, force: bool = False) -> dict[str, Any]:
    """Generate a complete 100% synthetic dataset inside `output_dir` (default: `data/`)."""
    out_dir = Path(output_dir) if output_dir is not None else DEFAULT_DATA_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "afi.db"

    if db_path.exists() and not force:
        raise FileExistsError(
            f"Refusing to overwrite existing database at {db_path}. "
            "Pass --force (or force=True) only on a disposable/demo directory."
        )

    counts = _populate_sqlite(db_path)

    official_path = out_dir / "official_sources.json"
    official_path.write_text(json.dumps(OFFICIAL_SOURCES_PAYLOAD, ensure_ascii=False, indent=2), encoding="utf-8")

    cahiers_path = out_dir / "zone_cahiers_index.json"
    cahiers_path.write_text(json.dumps(_build_cahiers_index(), ensure_ascii=False, indent=2), encoding="utf-8")

    from backend.db.build_derja_lexicon import build_lexicon

    lexicon = build_lexicon(
        out_path=out_dir / "derja_lexicon.json",
        versions_dir=out_dir / "lexicon_versions",
        save_snapshot=False,
    )
    ont_summary = _build_ontology_for_dir(out_dir)

    return {
        "output_dir": str(out_dir),
        "db_path": str(db_path),
        "sqlite_counts": counts,
        "lexicon_entries": lexicon["metadata"]["counts"]["total_entries"],
        "ontology_triples": ont_summary.get("total_triples", 0),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed 100% synthetic demo data for Dalila.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Target directory for generated demo files (default: data/).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow overwriting an existing afi.db in the target directory.",
    )
    args = parser.parse_args()
    try:
        summary = seed_demo(output_dir=args.output_dir, force=args.force)
    except FileExistsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("Synthetic demo seed complete:", json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
