CREATE TABLE IF NOT EXISTS documents (
 id serial PRIMARY KEY, name text NOT NULL, digest text NOT NULL, encoder text NOT NULL,
 UNIQUE(digest,encoder)
);
CREATE TABLE IF NOT EXISTS chunks (
 id serial PRIMARY KEY, doc int REFERENCES documents ON DELETE CASCADE,
 page int NOT NULL, body text NOT NULL, embedding vector NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts(
 id serial PRIMARY KEY, login text UNIQUE NOT NULL, salt bytea NOT NULL, password_hash bytea NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
 digest text PRIMARY KEY, owner int NOT NULL REFERENCES accounts ON DELETE CASCADE,
 expires timestamptz DEFAULT now()+interval '7 days'
);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner int REFERENCES accounts ON DELETE CASCADE;
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_digest_encoder_key;
CREATE UNIQUE INDEX IF NOT EXISTS personal_files ON documents(owner,digest,encoder);
CREATE TABLE IF NOT EXISTS turns(
 id serial PRIMARY KEY, owner int NOT NULL REFERENCES accounts ON DELETE CASCADE,
 thread uuid NOT NULL, question text NOT NULL, result jsonb NOT NULL,
 created timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS personal_history ON turns(owner,id);
