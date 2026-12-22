CREATE TABLE IF NOT EXISTS messages_recus (
  wamid     text PRIMARY KEY,        -- identifiant WhatsApp : Meta peut livrer deux fois le même message
  telephone text NOT NULL,
  texte     text NOT NULL,
  recu_le   timestamptz NOT NULL DEFAULT now(),
  traite    boolean NOT NULL DEFAULT false,
  essais    int NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS propositions (
  id         uuid PRIMARY KEY,
  telephone  text NOT NULL,
  type       text NOT NULL,
  resume     text NOT NULL,
  reponse    text NOT NULL,
  devis      jsonb,
  alertes    jsonb NOT NULL DEFAULT '[]',
  statut     text NOT NULL DEFAULT 'en_attente'
             CHECK (statut IN ('en_attente','remplacee','en_cours','envoyee','refusee','erreur')),
  cree_le    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS articles (
  reference text PRIMARY KEY,
  nom       text NOT NULL,
  prix_jour numeric(8,2) NOT NULL,
  stock     int NOT NULL
);
CREATE TABLE IF NOT EXISTS reservations (
  id        serial PRIMARY KEY,
  reference text NOT NULL REFERENCES articles,
  quantite  int NOT NULL,
  debut     date NOT NULL,
  fin       date NOT NULL
);

-- Catalogue inventé
INSERT INTO articles VALUES
  ('TENTE-3X3', 'Tente pliante 3 x 3 m', 45, 10),
  ('TENTE-6X3', 'Tente pliante 6 x 3 m', 80, 4),
  ('TABLE-8', 'Table ronde 8 personnes', 9, 40),
  ('CHAISE', 'Chaise pliante', 1.50, 300),
  ('SONO', 'Sono portable avec micro', 60, 3),
  ('GUIRLANDE', 'Guirlande lumineuse 20 m', 12, 15)
ON CONFLICT DO NOTHING;
INSERT INTO reservations (id, reference, quantite, debut, fin) VALUES (1, 'SONO', 2, '2027-06-11', '2027-06-14') ON CONFLICT DO NOTHING;
