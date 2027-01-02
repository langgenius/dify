package db

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"strings"
)

const envelopePrefix = "aes256gcm:v1:"

// MasterCipher encrypts and decrypts private keys at rest using AES-256-GCM.
type MasterCipher struct {
	aead cipher.AEAD
}

// NewMasterCipher derives a 256-bit AES-GCM key from masterSecret.
func NewMasterCipher(masterSecret string) (*MasterCipher, error) {
	if strings.TrimSpace(masterSecret) == "" {
		return nil, errors.New("KMS_MASTER_KEY is required when PostgreSQL persistence is enabled")
	}
	key := sha256.Sum256([]byte("dify-kms:master:v1:" + masterSecret))
	block, err := aes.NewCipher(key[:])
	if err != nil {
		return nil, err
	}
	aead, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	return &MasterCipher{aead: aead}, nil
}

// Encrypt wraps plaintext with AAD into a versioned envelope string.
func (c *MasterCipher) Encrypt(plaintext []byte, aad string) (string, error) {
	nonce := make([]byte, c.aead.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return "", err
	}
	sealed := c.aead.Seal(nonce, nonce, plaintext, []byte(aad))
	return envelopePrefix + base64.RawURLEncoding.EncodeToString(sealed), nil
}

// Decrypt unwraps a versioned envelope string and verifies AAD.
func (c *MasterCipher) Decrypt(envelope string, aad string) ([]byte, error) {
	if !strings.HasPrefix(envelope, envelopePrefix) {
		return nil, errors.New("unsupported key envelope prefix")
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimPrefix(envelope, envelopePrefix))
	if err != nil {
		return nil, fmt.Errorf("decode key envelope: %w", err)
	}
	nonceSize := c.aead.NonceSize()
	if len(raw) < nonceSize {
		return nil, errors.New("corrupted key envelope")
	}
	nonce, ciphertext := raw[:nonceSize], raw[nonceSize:]
	plaintext, err := c.aead.Open(nil, nonce, ciphertext, []byte(aad))
	if err != nil {
		return nil, fmt.Errorf("decrypt private key: %w", err)
	}
	return plaintext, nil
}
