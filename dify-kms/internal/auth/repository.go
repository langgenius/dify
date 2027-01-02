package auth

import "time"

// AppRoleRecord represents a persisted AppRole entry.
type AppRoleRecord struct {
	RoleID     string
	SecretHash [32]byte
	Policy     RolePolicy
}

// SessionData represents a persisted KMS_ACCESS_TOKEN session entry.
type SessionData struct {
	Policy    RolePolicy
	ExpiresAt time.Time
}

// Repository abstracts persistence for AppRole credentials and KMS sessions.
type Repository interface {
	UpsertAppRole(rec AppRoleRecord) error
	FindAppRoleByID(roleID string) (*AppRoleRecord, error)
	SaveSession(tokenHash [32]byte, data SessionData) error
	FindSession(tokenHash [32]byte) (*SessionData, error)
	DeleteSession(tokenHash [32]byte) error
	PruneExpiredSessions(now time.Time) error
}
