package jwks

import "time"

// KeyStore abstracts persistence for ES256 signing keys and their rotation state.
type KeyStore interface {
	LoadActiveRing() ([]*KeyEntry, error)
	SaveKey(entry *KeyEntry) error
	ActivateKey(kid string, activatedAt time.Time) error
	RetireVerifyOnlyKeys(retiredAt time.Time) (int, error)
}
