package db

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"github.com/langgenius/dify/dify-kms/internal/auth"
	"github.com/langgenius/dify/dify-kms/internal/jwks"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

func openTestDB(t *testing.T) *gorm.DB {
	t.Helper()
	gdb, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{
		Logger: logger.Default.LogMode(logger.Silent),
	})
	if err != nil {
		t.Fatalf("open sqlite test db: %v", err)
	}
	if err := gdb.AutoMigrate(&SigningKey{}, &AppRole{}, &SessionRecord{}); err != nil {
		t.Fatalf("AutoMigrate: %v", err)
	}
	return gdb
}

func TestApplyMigrationsSQLIdempotent(t *testing.T) {
	gdb, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{
		Logger: logger.Default.LogMode(logger.Silent),
	})
	if err != nil {
		t.Fatalf("open sqlite test db: %v", err)
	}
	if err := ApplyMigrations(context.Background(), gdb); err != nil {
		t.Fatalf("ApplyMigrations: %v", err)
	}
	if err := ApplyMigrations(context.Background(), gdb); err != nil {
		t.Fatalf("ApplyMigrations second run: %v", err)
	}
}

func TestMasterCipherEncryptDecryptAndAAD(t *testing.T) {
	cipher, err := NewMasterCipher("super-secret-master-key")
	if err != nil {
		t.Fatalf("NewMasterCipher: %v", err)
	}
	enc, err := cipher.Encrypt([]byte("private-der-bytes"), "kid-1|ES256")
	if err != nil {
		t.Fatalf("Encrypt: %v", err)
	}
	if !strings.HasPrefix(enc, envelopePrefix) || strings.Contains(enc, "private-der-bytes") {
		t.Fatalf("unexpected envelope: %s", enc)
	}
	dec, err := cipher.Decrypt(enc, "kid-1|ES256")
	if err != nil {
		t.Fatalf("Decrypt: %v", err)
	}
	if string(dec) != "private-der-bytes" {
		t.Fatalf("mismatch plaintext: %q", dec)
	}
	if _, err := cipher.Decrypt(enc, "kid-2|ES256"); err == nil {
		t.Fatal("expected AAD mismatch to fail decryption")
	}
}

func TestConfigValidation(t *testing.T) {
	cfg := Config{Host: "db_postgres", Port: 5432, User: "postgres", Password: "pw", DBName: "dify_kms"}
	name, err := cfg.ResolvedDBName()
	if err != nil || name != "dify_kms" {
		t.Fatalf("ResolvedDBName = (%q, %v)", name, err)
	}
	dsn, err := cfg.DSN("")
	if err != nil || !strings.Contains(dsn, "/dify_kms?") {
		t.Fatalf("DSN = (%q, %v)", dsn, err)
	}

	bad := Config{Host: "db_postgres", DBName: "dify_kms; DROP TABLE x"}
	if _, err := bad.ResolvedDBName(); err == nil {
		t.Fatal("expected invalid DB name to be rejected")
	}
}

func TestGormKeyStorePersistenceAndRestartRecovery(t *testing.T) {
	gdb := openTestDB(t)
	cipher, err := NewMasterCipher("test-master-key")
	if err != nil {
		t.Fatalf("NewMasterCipher: %v", err)
	}
	ks, err := NewGormKeyStore(gdb, cipher)
	if err != nil {
		t.Fatalf("NewGormKeyStore: %v", err)
	}

	// First startup generates and persists an initial ACTIVE key.
	mgr1, err := jwks.NewManagerWithStore("dify-kms", 5*time.Minute, time.Hour, ks)
	if err != nil {
		t.Fatalf("NewManagerWithStore #1: %v", err)
	}
	v1Resp, err := mgr1.SignJWT(jwks.SignRequest{Aud: "app-runtime", Sub: "run:1", Scope: "run:execute"})
	if err != nil {
		t.Fatalf("SignJWT v1: %v", err)
	}

	// Verify private key is stored encrypted in kms_signing_keys.
	var row SigningKey
	if err := gdb.Where("kid = ?", v1Resp.KID).First(&row).Error; err != nil {
		t.Fatalf("query kms_signing_keys: %v", err)
	}
	if !strings.HasPrefix(row.PrivateKeyEncrypted, envelopePrefix) {
		t.Fatalf("expected encrypted private key envelope, got %q", row.PrivateKeyEncrypted)
	}

	// Simulate restart: new Manager reloads the persisted ACTIVE key instead of generating a new one.
	mgr2, err := jwks.NewManagerWithStore("dify-kms", 5*time.Minute, time.Hour, ks)
	if err != nil {
		t.Fatalf("NewManagerWithStore #2: %v", err)
	}
	afterRestart, err := mgr2.SignJWT(jwks.SignRequest{Aud: "app-runtime", Sub: "run:2", Scope: "run:execute"})
	if err != nil {
		t.Fatalf("SignJWT after restart: %v", err)
	}
	if afterRestart.KID != v1Resp.KID {
		t.Fatalf("expected reloaded KID %q, got %q", v1Resp.KID, afterRestart.KID)
	}

	// 3-stage rotation persists across restarts.
	v2KID, err := mgr2.PrePublish()
	if err != nil {
		t.Fatalf("PrePublish: %v", err)
	}
	if err := mgr2.Activate(v2KID); err != nil {
		t.Fatalf("Activate: %v", err)
	}
	mgr3, err := jwks.NewManagerWithStore("dify-kms", 5*time.Minute, time.Hour, ks)
	if err != nil {
		t.Fatalf("NewManagerWithStore #3: %v", err)
	}
	if len(mgr3.JWKS().Keys) != 2 {
		t.Fatalf("expected 2 keys (ACTIVE + VERIFY_ONLY) after restart, got %d", len(mgr3.JWKS().Keys))
	}
	if retired := mgr3.RetireVerifyOnly(); retired != 1 {
		t.Fatalf("expected 1 retired key, got %d", retired)
	}
	mgr4, err := jwks.NewManagerWithStore("dify-kms", 5*time.Minute, time.Hour, ks)
	if err != nil {
		t.Fatalf("NewManagerWithStore #4: %v", err)
	}
	if len(mgr4.JWKS().Keys) != 1 || mgr4.JWKS().Keys[0].Kid != v2KID {
		t.Fatalf("expected only v2 (%s) after retire & restart, got %#v", v2KID, mgr4.JWKS().Keys)
	}
}

func TestGormAuthRepositoryPersistenceAcrossRestarts(t *testing.T) {
	gdb := openTestDB(t)
	repo, err := NewGormAuthRepository(gdb)
	if err != nil {
		t.Fatalf("NewGormAuthRepository: %v", err)
	}
	store1 := auth.NewStoreWithRepository(time.Hour, repo)
	roleID, secretID, err := store1.CreateOrRotateRole(auth.RolePolicy{
		Name:             "dify-api",
		AllowedAudiences: []string{"app-runtime"},
		AllowedScopes:    []string{"run:execute"},
		CanSignJWT:       true,
	})
	if err != nil {
		t.Fatalf("CreateOrRotateRole: %v", err)
	}
	sess, err := store1.LoginAppRole(roleID, secretID)
	if err != nil {
		t.Fatalf("LoginAppRole: %v", err)
	}

	// New Store instance (simulating restart or second KMS replica) authenticates the persisted session.
	store2 := auth.NewStoreWithRepository(time.Hour, repo)
	pol, err := store2.AuthenticateSession(sess.AccessToken)
	if err != nil {
		t.Fatalf("AuthenticateSession on replica: %v", err)
	}
	if pol.Name != "dify-api" || !pol.AllowsSign("app-runtime", "run:execute") {
		t.Fatalf("unexpected policy: %#v", pol)
	}
}
