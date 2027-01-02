package db

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/langgenius/dify/dify-kms/internal/auth"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// GormAuthRepository persists AppRole credentials and KMS_ACCESS_TOKEN sessions in PostgreSQL.
type GormAuthRepository struct {
	db *gorm.DB
}

// NewGormAuthRepository creates a GORM-backed auth.Repository.
func NewGormAuthRepository(gdb *gorm.DB) (*GormAuthRepository, error) {
	if gdb == nil {
		return nil, errors.New("gorm db is required")
	}
	return &GormAuthRepository{db: gdb}, nil
}

func (r *GormAuthRepository) UpsertAppRole(rec auth.AppRoleRecord) error {
	audJSON, err := json.Marshal(rec.Policy.AllowedAudiences)
	if err != nil {
		return err
	}
	scopeJSON, err := json.Marshal(rec.Policy.AllowedScopes)
	if err != nil {
		return err
	}
	now := time.Now().UTC()
	row := AppRole{
		RoleName:             rec.Policy.Name,
		RoleID:               rec.RoleID,
		SecretHash:           hex.EncodeToString(rec.SecretHash[:]),
		AllowedAudiencesJSON: string(audJSON),
		AllowedScopesJSON:    string(scopeJSON),
		CanSignJWT:           rec.Policy.CanSignJWT,
		CanRotate:            rec.Policy.CanRotate,
		CreatedAt:            now,
		UpdatedAt:            now,
	}
	return r.db.Clauses(clause.OnConflict{
		Columns: []clause.Column{{Name: "role_name"}},
		DoUpdates: clause.AssignmentColumns([]string{
			"role_id", "secret_hash", "allowed_audiences_json",
			"allowed_scopes_json", "can_sign_jwt", "can_rotate", "updated_at",
		}),
	}).Create(&row).Error
}

func (r *GormAuthRepository) FindAppRoleByID(roleID string) (*auth.AppRoleRecord, error) {
	var row AppRole
	err := r.db.Where("role_id = ?", roleID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	hashBytes, err := hex.DecodeString(row.SecretHash)
	if err != nil || len(hashBytes) != 32 {
		return nil, fmt.Errorf("corrupted secret hash for role %q", row.RoleName)
	}
	var auds, scopes []string
	if err := json.Unmarshal([]byte(row.AllowedAudiencesJSON), &auds); err != nil {
		return nil, err
	}
	if err := json.Unmarshal([]byte(row.AllowedScopesJSON), &scopes); err != nil {
		return nil, err
	}
	var secretHash [32]byte
	copy(secretHash[:], hashBytes)
	return &auth.AppRoleRecord{
		RoleID:     row.RoleID,
		SecretHash: secretHash,
		Policy: auth.RolePolicy{
			Name:             row.RoleName,
			AllowedAudiences: auds,
			AllowedScopes:    scopes,
			CanSignJWT:       row.CanSignJWT,
			CanRotate:        row.CanRotate,
		},
	}, nil
}

func (r *GormAuthRepository) SaveSession(tokenHash [32]byte, data auth.SessionData) error {
	policyJSON, err := json.Marshal(data.Policy)
	if err != nil {
		return err
	}
	row := SessionRecord{
		TokenHash:  hex.EncodeToString(tokenHash[:]),
		RoleName:   data.Policy.Name,
		PolicyJSON: string(policyJSON),
		ExpiresAt:  data.ExpiresAt.UTC(),
		CreatedAt:  time.Now().UTC(),
	}
	return r.db.Create(&row).Error
}

func (r *GormAuthRepository) FindSession(tokenHash [32]byte) (*auth.SessionData, error) {
	var row SessionRecord
	err := r.db.Where("token_hash = ?", hex.EncodeToString(tokenHash[:])).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var policy auth.RolePolicy
	if err := json.Unmarshal([]byte(row.PolicyJSON), &policy); err != nil {
		return nil, err
	}
	return &auth.SessionData{
		Policy:    policy,
		ExpiresAt: row.ExpiresAt.UTC(),
	}, nil
}

func (r *GormAuthRepository) DeleteSession(tokenHash [32]byte) error {
	return r.db.Where("token_hash = ?", hex.EncodeToString(tokenHash[:])).Delete(&SessionRecord{}).Error
}

func (r *GormAuthRepository) PruneExpiredSessions(now time.Time) error {
	return r.db.Where("expires_at <= ?", now.UTC()).Delete(&SessionRecord{}).Error
}
