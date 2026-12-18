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


-- Notes rattachées à un cours de l'école (clé = uid iCal + début)
CREATE TABLE IF NOT EXISTS notes_cours (
  cle TEXT PRIMARY KEY,
  note TEXT NOT NULL DEFAULT ''
);

-- Démarchage : entreprises où Léo propose sa candidature (a_contacter -> contactee -> candidatee ; ou ignoree,
-- dont seul le nom reste pour ne plus la proposer)
CREATE TABLE IF NOT EXISTS entreprises (
  id INTEGER PRIMARY KEY,
  nom TEXT NOT NULL,
  cle TEXT NOT NULL UNIQUE,      -- nom en minuscules (même clé que le chat)
  domaine TEXT DEFAULT '',       -- Cyber / Réseau / ESN / Éditeur / DSI
  ville TEXT DEFAULT '',
  site TEXT DEFAULT '',
  statut TEXT NOT NULL DEFAULT 'a_contacter',
  cree_le TEXT NOT NULL DEFAULT (datetime('now')),
  maj_le TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Copie de l'Excel OneDrive (une seule ligne : la dernière ; mise à jour à chaque écriture d'Ultron)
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


-- Téléphones abonnés aux notifications (Web Push)
CREATE TABLE IF NOT EXISTS abonnements (
  endpoint TEXT PRIMARY KEY,
  cles TEXT NOT NULL,            -- JSON : p256dh, auth
  cree_le TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS reglages (
  cle TEXT PRIMARY KEY,
  valeur TEXT NOT NULL
);
