-- Create "kms_signing_keys" table
CREATE TABLE IF NOT EXISTS "kms_signing_keys" (
  "kid" character varying(128) NOT NULL,
  "key_alias" character varying(64) NOT NULL DEFAULT 'inner-jwt-signing',
  "algorithm" character varying(16) NOT NULL DEFAULT 'ES256',
  "state" character varying(24) NOT NULL,
  "public_jwk_json" text NOT NULL,
  "private_key_encrypted" text NOT NULL,
  "created_at" timestamptz NOT NULL,
  "activated_at" timestamptz NULL,
  "retired_at" timestamptz NULL,
  "updated_at" timestamptz NOT NULL,
  PRIMARY KEY ("kid")
);

-- Create index "idx_kms_signing_keys_alias_state" to table: "kms_signing_keys"
CREATE INDEX IF NOT EXISTS "idx_kms_signing_keys_alias_state" ON "kms_signing_keys" ("key_alias", "state");

-- Create "kms_approles" table
CREATE TABLE IF NOT EXISTS "kms_approles" (
  "role_name" character varying(128) NOT NULL,
  "role_id" character varying(128) NOT NULL,
  "secret_hash" character(64) NOT NULL,
  "allowed_audiences_json" text NOT NULL,
  "allowed_scopes_json" text NOT NULL,
  "can_sign_jwt" boolean NOT NULL DEFAULT false,
  "can_rotate" boolean NOT NULL DEFAULT false,
  "created_at" timestamptz NOT NULL,
  "updated_at" timestamptz NOT NULL,
  PRIMARY KEY ("role_name")
);

-- Create unique index "idx_kms_approles_role_id" to table: "kms_approles"
CREATE UNIQUE INDEX IF NOT EXISTS "idx_kms_approles_role_id" ON "kms_approles" ("role_id");

-- Create "kms_sessions" table
CREATE TABLE IF NOT EXISTS "kms_sessions" (
  "token_hash" character(64) NOT NULL,
  "role_name" character varying(128) NOT NULL,
  "policy_json" text NOT NULL,
  "expires_at" timestamptz NOT NULL,
  "created_at" timestamptz NOT NULL,
  PRIMARY KEY ("token_hash")
);

-- Create index "idx_kms_sessions_role_name" to table: "kms_sessions"
CREATE INDEX IF NOT EXISTS "idx_kms_sessions_role_name" ON "kms_sessions" ("role_name");

-- Create index "idx_kms_sessions_expires_at" to table: "kms_sessions"
CREATE INDEX IF NOT EXISTS "idx_kms_sessions_expires_at" ON "kms_sessions" ("expires_at");
