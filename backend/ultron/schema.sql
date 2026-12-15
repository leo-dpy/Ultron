-- Ultron : une seule base SQLite (données de Léo + cache API).
PRAGMA journal_mode = WAL;

-- Tâches de l'accueil
CREATE TABLE IF NOT EXISTS taches (
  id INTEGER PRIMARY KEY,
  libelle TEXT NOT NULL,
  echeance TEXT DEFAULT '',
  faite INTEGER NOT NULL DEFAULT 0,
  cree_le TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Planning perso (l'école vient de l'iCal, en lecture seule)
CREATE TABLE IF NOT EXISTS evenements (
  id INTEGER PRIMARY KEY,
  titre TEXT NOT NULL,
  debut TEXT NOT NULL,          -- ISO local, ex. 2026-12-15T19:30
  fin TEXT DEFAULT '',
  detail TEXT DEFAULT '',
  note TEXT DEFAULT ''
);

-- Notes rattachées à un cours de l'école (clé = uid iCal + début)
CREATE TABLE IF NOT EXISTS notes_cours (
  cle TEXT PRIMARY KEY,
  note TEXT NOT NULL DEFAULT ''
);

-- Offres : proposee -> en_cours -> candidatee ; ou ignoree / expiree
CREATE TABLE IF NOT EXISTS offres (
  id INTEGER PRIMARY KEY,
  url TEXT DEFAULT '',
  titre TEXT NOT NULL DEFAULT '',
  entreprise TEXT NOT NULL DEFAULT '',
  type TEXT DEFAULT '',          -- Stage / Alternance
  lieu TEXT DEFAULT '',
  correspondance INTEGER,        -- % estimé par Ultron
  colle TEXT DEFAULT '',
  bloque TEXT DEFAULT '',
  resume TEXT DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manuel',   -- manuel / auto
  statut TEXT NOT NULL DEFAULT 'proposee',
  lettre TEXT DEFAULT '',
  suivi TEXT DEFAULT '',         -- côté Excel : Entretien / Refusé / réponse
  date_envoi TEXT DEFAULT '',
  cree_le TEXT NOT NULL DEFAULT (datetime('now')),
  maj_le TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Relances prévues (après « J'ai envoyé »)
CREATE TABLE IF NOT EXISTS relances (
  id INTEGER PRIMARY KEY,
  entreprise TEXT NOT NULL,
  offre_id INTEGER,
  numero INTEGER NOT NULL,
  date_prevue TEXT NOT NULL,     -- AAAA-MM-JJ
  faite TEXT DEFAULT ''          -- date quand faite
);

-- Dernière lecture de l'Excel OneDrive (source de vérité, jamais modifiée ici)
CREATE TABLE IF NOT EXISTS excel_lecture (
  id INTEGER PRIMARY KEY,
  lu_le TEXT NOT NULL,
  lignes TEXT NOT NULL           -- JSON
);

-- Chats de candidature
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  candidature TEXT NOT NULL,     -- clé : nom de l'entreprise (minuscules)
  role TEXT NOT NULL,            -- moi / ultron / recap
  texte TEXT NOT NULL,
  cree_le TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Questions posées à Ultron / Vision / Jarvis / Friday
CREATE TABLE IF NOT EXISTS demandes (
  id INTEGER PRIMARY KEY,
  mode TEXT NOT NULL,
  page TEXT NOT NULL DEFAULT '',
  question TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'en_cours',  -- en_cours / fini / erreur
  etapes TEXT NOT NULL DEFAULT '[]',        -- JSON
  reponse TEXT DEFAULT '',
  duree_ms INTEGER,
  cree_le TEXT NOT NULL DEFAULT (datetime('now')),
  fini_le TEXT DEFAULT ''
);

-- Avis de Vision, gardés jusqu'à la fin du match
CREATE TABLE IF NOT EXISTS avis (
  match_id TEXT PRIMARY KEY,
  ligue TEXT NOT NULL,
  contenu TEXT NOT NULL,         -- JSON
  cree_le TEXT NOT NULL,
  expire_le TEXT NOT NULL
);

-- Cache des API (durée de vie courte)
CREATE TABLE IF NOT EXISTS cache (
  cle TEXT PRIMARY KEY,
  valeur TEXT NOT NULL,
  recupere_le TEXT NOT NULL,
  expire_le REAL NOT NULL
);

-- État supposé des appareils IR (clim, chauffage, TV) et dernier état connu
CREATE TABLE IF NOT EXISTS appareils (
  cle TEXT PRIMARY KEY,
  allume INTEGER NOT NULL DEFAULT 0,
  couleur TEXT DEFAULT '',
  maj_le TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reglages (
  cle TEXT PRIMARY KEY,
  valeur TEXT NOT NULL
);
