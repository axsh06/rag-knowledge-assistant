CREATE TABLE IF NOT EXISTS documents (
 id serial PRIMARY KEY, name text NOT NULL, digest text NOT NULL, encoder text NOT NULL,
 UNIQUE(digest,encoder)
);
CREATE TABLE IF NOT EXISTS chunks (
 id serial PRIMARY KEY, doc int REFERENCES documents ON DELETE CASCADE,
 page int NOT NULL, body text NOT NULL, embedding vector NOT NULL
);
