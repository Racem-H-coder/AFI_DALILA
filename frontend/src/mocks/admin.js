// DEMO DATA ONLY — shapes mirror backend/services/learning.py
// (chatbot_learning_audit, get_unrecognized_questions) and
// backend/services/sources.py (chatbot_source_configs).

export const DEMO_AUDIT = {
  summary: { published: 3, rejected: 2, rolled_back: 0, total: 5 },
  entries: [
    { id: 5, candidate_type: 'synonym', term: '9at3a', lang_tag: 'tn-Latn', target_concept: 'afi:Lot', proposed_answer: null, source_ref: 'afi.db:lots', distinct_sessions: 6, status: 'published', rejection_reason: null, created_at: '2026-11-27T09:12:00', rolled_back_at: null },
    { id: 4, candidate_type: 'synonym', term: 'البور', lang_tag: 'tn-Arab', target_concept: 'afi:Port', proposed_answer: null, source_ref: 'afi.db:zone_commodites', distinct_sessions: 4, status: 'published', rejection_reason: null, created_at: '2026-11-27T09:12:00', rolled_back_at: null },
    { id: 3, candidate_type: 'knowledge', term: 'prix terrain Sfax 20 DT', lang_tag: 'fr', target_concept: 'afi:Lot', proposed_answer: 'Le prix est 20 DT/m²', source_ref: null, distinct_sessions: 1, status: 'rejected', rejection_reason: 'no_verifiable_source + single_session', created_at: '2026-11-26T17:40:00', rolled_back_at: null },
    { id: 2, candidate_type: 'synonym', term: 'kredi', lang_tag: 'tr', target_concept: 'afi:ServiceHypotheque', proposed_answer: null, source_ref: 'kb:19', distinct_sessions: 3, status: 'published', rejection_reason: null, created_at: '2026-11-26T11:03:00', rolled_back_at: null },
    { id: 1, candidate_type: 'synonym', term: 'gratuit', lang_tag: 'fr', target_concept: 'afi:Prix', proposed_answer: null, source_ref: null, distinct_sessions: 1, status: 'rejected', rejection_reason: 'regression_failed_core_term:prix', created_at: '2026-11-25T15:22:00', rolled_back_at: null },
  ],
};

export const DEMO_SOURCES = {
  count: 4,
  sources: [
    { id: 1, name: 'Tunisia Investment Authority', acronym: 'TIA', url: 'https://www.tia.gov.tn', category: 'officielle', enabled: 1, status: 'ok', last_fetched_at: '2026-11-24T03:00:00', last_error: null },
    { id: 2, name: 'Agence de Promotion de l’Industrie et de l’Innovation', acronym: 'APII', url: 'https://www.tunisieindustrie.nat.tn', category: 'officielle', enabled: 1, status: 'ok', last_fetched_at: '2026-11-24T03:00:00', last_error: null },
    { id: 3, name: 'Agence de Promotion des Investissements Agricoles', acronym: 'APIA', url: 'https://www.apia.com.tn', category: 'officielle', enabled: 1, status: 'ok', last_fetched_at: '2026-11-24T03:01:00', last_error: null },
    { id: 4, name: 'Services AFI', acronym: 'AFI', url: 'https://www.afi.nat.tn', category: 'officielle', enabled: 1, status: 'failed', last_fetched_at: '2026-11-17T03:00:00', last_error: 'captcha_detected' },
  ],
};

export const DEMO_UNRECOGNIZED = {
  count: 4,
  items: [
    { log_id: 991, question_anonymized: 'chnowa el wra9 mta3 el hypothèque ya5i', lang: 'tn', avis: -1, flagged_as_incomplete: true, traite: false, created_at: '2026-11-27T10:21:00' },
    { log_id: 978, question_anonymized: 'n7eb dépôt 9rib mel autoroute fi Sousse', lang: 'tn', avis: null, flagged_as_incomplete: true, traite: false, created_at: '2026-11-27T08:02:00' },
    { log_id: 960, question_anonymized: 'واش كاين أرض قريبة للحدود الجزائرية', lang: 'dz', avis: -1, flagged_as_incomplete: true, traite: false, created_at: '2026-11-26T19:44:00' },
    { log_id: 944, question_anonymized: 'شن الأوراق اللي نحتاجها للبتة', lang: 'ly', avis: null, flagged_as_incomplete: true, traite: false, created_at: '2026-11-26T14:10:00' },
  ],
};
