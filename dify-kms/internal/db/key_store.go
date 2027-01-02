package db

import (
	"crypto/ecdsa"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/langgenius/dify/dify-kms/internal/jwks"
	"gorm.io/gorm"
)

const defaultKeyAlias = "inner-jwt-signing"

// GormKeyStore persists ES256 signing keys in PostgreSQL with AES-256-GCM encrypted private keys.
type GormKeyStore struct {
	db     *gorm.DB
	cipher *MasterCipher
	alias  string
}

// NewGormKeyStore creates a GORM-backed jwks.KeyStore.
func NewGormKeyStore(gdb *gorm.DB, cipher *MasterCipher) (*GormKeyStore, error) {
	if gdb == nil {
		return nil, errors.New("gorm db is required")
	}
	if cipher == nil {
		return nil, errors.New("master cipher is required")
	}
	return &GormKeyStore{
		db:     gdb,
		cipher: cipher,
		alias:  defaultKeyAlias,
	}, nil
}

func keyAAD(kid, alg string) string {
	return kid + "|" + alg
}

// LoadActiveRing loads all non-retired keys (PRE_PUBLISH, ACTIVE, VERIFY_ONLY) and decrypts their private keys.
func (s *GormKeyStore) LoadActiveRing() ([]*jwks.KeyEntry, error) {
	var rows []SigningKey
	err := s.db.Where("key_alias = ? AND state IN ?", s.alias, []string{
		string(jwks.StatePrePublish),
		string(jwks.StateActive),
		string(jwks.StateVerifyOnly),
	}).Order("created_at ASC").Find(&rows).Error
	if err != nil {
		return nil, fmt.Errorf("load signing keys: %w", err)
	}

	entries := make([]*jwks.KeyEntry, 0, len(rows))
	for _, row := range rows {
		der, err := s.cipher.Decrypt(row.PrivateKeyEncrypted, keyAAD(row.KID, row.Algorithm))
		if err != nil {
			return nil, fmt.Errorf("decrypt key %q: %w", row.KID, err)
		}
		parsed, err := x509.ParsePKCS8PrivateKey(der)
		if err != nil {
			return nil, fmt.Errorf("parse pkcs8 key %q: %w", row.KID, err)
		}
		ecKey, ok := parsed.(*ecdsa.PrivateKey)
		if !ok {
			return nil, fmt.Errorf("key %q is not an ECDSA private key", row.KID)
		}
		entry := &jwks.KeyEntry{
			KID:        row.KID,
			PrivateKey: ecKey,
			State:      jwks.KeyState(row.State),
			CreatedAt:  row.CreatedAt.UTC(),
		}
		if row.ActivatedAt != nil {
			entry.ActivatedAt = row.ActivatedAt.UTC()
		}
		if row.RetiredAt != nil {
			entry.RetiredAt = row.RetiredAt.UTC()
		}
		entries = append(entries, entry)
	}
	return entries, nil
}

// SaveKey encrypts entry.PrivateKey and inserts the signing key record.
func (s *GormKeyStore) SaveKey(entry *jwks.KeyEntry) error {
	der, err := x509.MarshalPKCS8PrivateKey(entry.PrivateKey)
	if err != nil {
		return fmt.Errorf("marshal pkcs8 key: %w", err)
	}
	enc, err := s.cipher.Encrypt(der, keyAAD(entry.KID, "ES256"))
	if err != nil {
		return fmt.Errorf("encrypt private key: %w", err)
	}
	pubJSON, err := json.Marshal(jwks.PublicJWKFromKey(entry.KID, &entry.PrivateKey.PublicKey))
	if err != nil {
		return fmt.Errorf("marshal public jwk: %w", err)
	}
	now := time.Now().UTC()
	row := SigningKey{
		KID:                 entry.KID,
		KeyAlias:            s.alias,
		Algorithm:           "ES256",
		State:               string(entry.State),
		PublicJWKJSON:       string(pubJSON),
		PrivateKeyEncrypted: enc,
		CreatedAt:           entry.CreatedAt.UTC(),
		UpdatedAt:           now,
	}
	if !entry.ActivatedAt.IsZero() {
		t := entry.ActivatedAt.UTC()
		row.ActivatedAt = &t
	}
	if !entry.RetiredAt.IsZero() {
		t := entry.RetiredAt.UTC()
		row.RetiredAt = &t
	}
	return s.db.Create(&row).Error
}

// ActivateKey atomically demotes any ACTIVE key to VERIFY_ONLY and promotes kid (PRE_PUBLISH -> ACTIVE).
func (s *GormKeyStore) ActivateKey(kid string, activatedAt time.Time) error {
	ts := activatedAt.UTC()
	return s.db.Transaction(func(tx *gorm.DB) error {
		var target SigningKey
		if err := tx.Where("kid = ? AND key_alias = ? AND state = ?", kid, s.alias, string(jwks.StatePrePublish)).First(&target).Error; err != nil {
			return fmt.Errorf("pre-published key %q not found: %w", kid, err)
		}
		if err := tx.Model(&SigningKey{}).
			Where("key_alias = ? AND state = ?", s.alias, string(jwks.StateActive)).
			Updates(map[string]any{"state": string(jwks.StateVerifyOnly), "updated_at": ts}).Error; err != nil {
			return err
		}
		return tx.Model(&SigningKey{}).
			Where("kid = ? AND key_alias = ?", kid, s.alias).
			Updates(map[string]any{"state": string(jwks.StateActive), "activated_at": ts, "updated_at": ts}).Error
	})
}

// RetireVerifyOnlyKeys marks all VERIFY_ONLY keys as RETIRED.
func (s *GormKeyStore) RetireVerifyOnlyKeys(retiredAt time.Time) (int, error) {
	ts := retiredAt.UTC()
	res := s.db.Model(&SigningKey{}).
		Where("key_alias = ? AND state = ?", s.alias, string(jwks.StateVerifyOnly)).
		Updates(map[string]any{"state": string(jwks.StateRetired), "retired_at": ts, "updated_at": ts})
	return int(res.RowsAffected), res.Error
}
