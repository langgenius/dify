package db

import (
	"context"
	"fmt"
	"io/fs"
	"sort"
	"strings"
	"time"

	"github.com/langgenius/dify/dify-kms/migrations"
	"gorm.io/gorm"
)

type schemaMigration struct {
	Version   string    `gorm:"column:version;primaryKey;type:varchar(64)"`
	AppliedAt time.Time `gorm:"column:applied_at;not null"`
}

func (schemaMigration) TableName() string { return "kms_schema_migrations" }

// ApplyMigrations applies embedded Atlas SQL migrations in lexicographical order.
// For production deployments managed externally by `atlas migrate apply`, disable
// startup auto-migration via -auto-migrate=false.
func ApplyMigrations(ctx context.Context, gdb *gorm.DB) error {
	if err := gdb.WithContext(ctx).Exec(`
		CREATE TABLE IF NOT EXISTS kms_schema_migrations (
			version VARCHAR(64) PRIMARY KEY,
			applied_at TIMESTAMPTZ NOT NULL
		)
	`).Error; err != nil {
		return fmt.Errorf("ensure kms_schema_migrations table: %w", err)
	}

	entries, err := fs.ReadDir(migrations.FS, ".")
	if err != nil {
		return fmt.Errorf("read embedded migrations: %w", err)
	}
	files := make([]string, 0, len(entries))
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".sql") {
			files = append(files, e.Name())
		}
	}
	sort.Strings(files)

	for _, name := range files {
		var count int64
		if err := gdb.WithContext(ctx).Model(&schemaMigration{}).Where("version = ?", name).Count(&count).Error; err != nil {
			return fmt.Errorf("check migration %s: %w", name, err)
		}
		if count > 0 {
			continue
		}
		raw, err := fs.ReadFile(migrations.FS, name)
		if err != nil {
			return fmt.Errorf("read migration %s: %w", name, err)
		}
		if err := gdb.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			for _, stmt := range splitSQLStatements(string(raw)) {
				if err := tx.Exec(stmt).Error; err != nil {
					return fmt.Errorf("execute %s: %w", name, err)
				}
			}
			return tx.Create(&schemaMigration{Version: name, AppliedAt: time.Now().UTC()}).Error
		}); err != nil {
			return err
		}
	}
	return nil
}

func splitSQLStatements(sqlText string) []string {
	parts := strings.Split(sqlText, ";")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		trimmed := strings.TrimSpace(p)
		if trimmed == "" {
			continue
		}
		out = append(out, trimmed)
	}
	return out
}
