package db

import "time"

// SigningKey persists an ES256 signing keypair (with private key encrypted at rest)
// and its 3-stage Zero-401 rotation lifecycle state in the dedicated KMS database.
type SigningKey struct {
	KID                 string     `gorm:"column:kid;primaryKey;type:varchar(128)"`
	KeyAlias            string     `gorm:"column:key_alias;type:varchar(64);not null;default:'inner-jwt-signing';index:idx_kms_signing_keys_alias_state"`
	Algorithm           string     `gorm:"column:algorithm;type:varchar(16);not null;default:'ES256'"`
	State               string     `gorm:"column:state;type:varchar(24);not null;index:idx_kms_signing_keys_alias_state"`
	PublicJWKJSON       string     `gorm:"column:public_jwk_json;type:text;not null"`
	PrivateKeyEncrypted string     `gorm:"column:private_key_encrypted;type:text;not null"`
	CreatedAt           time.Time  `gorm:"column:created_at;not null"`
	ActivatedAt         *time.Time `gorm:"column:activated_at"`
	RetiredAt           *time.Time `gorm:"column:retired_at"`
	UpdatedAt           time.Time  `gorm:"column:updated_at;not null"`
}

func (SigningKey) TableName() string { return "kms_signing_keys" }

// AppRole persists service AppRole credentials (hashed secret_id) and least-privilege ACLs.
type AppRole struct {
	RoleName             string    `gorm:"column:role_name;primaryKey;type:varchar(128)"`
	RoleID               string    `gorm:"column:role_id;type:varchar(128);not null;uniqueIndex:idx_kms_approles_role_id"`
	SecretHash           string    `gorm:"column:secret_hash;type:char(64);not null"`
	AllowedAudiencesJSON string    `gorm:"column:allowed_audiences_json;type:text;not null"`
	AllowedScopesJSON    string    `gorm:"column:allowed_scopes_json;type:text;not null"`
	CanSignJWT           bool      `gorm:"column:can_sign_jwt;not null;default:false"`
	CanRotate            bool      `gorm:"column:can_rotate;not null;default:false"`
	CreatedAt            time.Time `gorm:"column:created_at;not null"`
	UpdatedAt            time.Time `gorm:"column:updated_at;not null"`
}

func (AppRole) TableName() string { return "kms_approles" }

// SessionRecord persists hashed KMS_ACCESS_TOKEN sessions so multi-replica KMS instances share auth state.
type SessionRecord struct {
	TokenHash  string    `gorm:"column:token_hash;primaryKey;type:char(64)"`
	RoleName   string    `gorm:"column:role_name;type:varchar(128);not null;index:idx_kms_sessions_role_name"`
	PolicyJSON string    `gorm:"column:policy_json;type:text;not null"`
	ExpiresAt  time.Time `gorm:"column:expires_at;not null;index:idx_kms_sessions_expires_at"`
	CreatedAt  time.Time `gorm:"column:created_at;not null"`
}

func (SessionRecord) TableName() string { return "kms_sessions" }
