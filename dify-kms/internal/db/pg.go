package db

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

var validDBName = regexp.MustCompile(`^[a-zA-Z_][a-zA-Z0-9_]{0,62}$`)

// Config holds PostgreSQL connection parameters for the dedicated KMS database.
type Config struct {
	DatabaseURL string
	Host        string
	Port        int
	User        string
	Password    string
	DBName      string
	SSLMode     string
	AutoMigrate bool
}

// Enabled reports whether PostgreSQL persistence is configured.
func (c Config) Enabled() bool {
	return strings.TrimSpace(c.DatabaseURL) != "" || strings.TrimSpace(c.Host) != ""
}

// ResolvedDBName returns the target database name (default: dify_kms).
func (c Config) ResolvedDBName() (string, error) {
	if strings.TrimSpace(c.DatabaseURL) != "" {
		u, err := url.Parse(c.DatabaseURL)
		if err != nil {
			return "", fmt.Errorf("parse KMS_DATABASE_URL: %w", err)
		}
		name := strings.TrimPrefix(u.Path, "/")
		if name == "" {
			return "", errors.New("KMS_DATABASE_URL must specify a database name")
		}
		if !validDBName.MatchString(name) {
			return "", fmt.Errorf("invalid KMS database name %q", name)
		}
		return name, nil
	}
	name := strings.TrimSpace(c.DBName)
	if name == "" {
		name = "dify_kms"
	}
	if !validDBName.MatchString(name) {
		return "", fmt.Errorf("invalid KMS database name %q", name)
	}
	return name, nil
}

// DSN builds a postgres:// connection URL for dbName (or the configured target DB if empty).
func (c Config) DSN(dbNameOverride string) (string, error) {
	if strings.TrimSpace(c.DatabaseURL) != "" {
		u, err := url.Parse(c.DatabaseURL)
		if err != nil {
			return "", fmt.Errorf("parse KMS_DATABASE_URL: %w", err)
		}
		if dbNameOverride != "" {
			u.Path = "/" + dbNameOverride
		}
		return u.String(), nil
	}
	host := strings.TrimSpace(c.Host)
	if host == "" {
		return "", errors.New("KMS_DB_HOST is required")
	}
	port := c.Port
	if port <= 0 {
		port = 5432
	}
	user := strings.TrimSpace(c.User)
	if user == "" {
		user = "postgres"
	}
	dbName := dbNameOverride
	if dbName == "" {
		var err error
		dbName, err = c.ResolvedDBName()
		if err != nil {
			return "", err
		}
	}
	sslMode := strings.TrimSpace(c.SSLMode)
	if sslMode == "" {
		sslMode = "disable"
	}
	u := &url.URL{
		Scheme: "postgres",
		User:   url.UserPassword(user, c.Password),
		Host:   fmt.Sprintf("%s:%d", host, port),
		Path:   "/" + dbName,
	}
	q := u.Query()
	q.Set("sslmode", sslMode)
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// EnsureDatabase connects to the PostgreSQL maintenance DB ("postgres") and creates
// the dedicated KMS database if it does not already exist.
func EnsureDatabase(ctx context.Context, cfg Config) error {
	dbName, err := cfg.ResolvedDBName()
	if err != nil {
		return err
	}
	adminDSN, err := cfg.DSN("postgres")
	if err != nil {
		return err
	}
	adminDB, err := gorm.Open(postgres.Open(adminDSN), &gorm.Config{
		Logger: logger.Default.LogMode(logger.Silent),
	})
	if err != nil {
		return fmt.Errorf("connect postgres maintenance db: %w", err)
	}
	sqlDB, err := adminDB.DB()
	if err != nil {
		return err
	}
	defer sqlDB.Close()

	var exists int
	err = sqlDB.QueryRowContext(ctx, "SELECT 1 FROM pg_database WHERE datname = $1", dbName).Scan(&exists)
	if err == nil {
		return nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return fmt.Errorf("check database %q existence: %w", dbName, err)
	}
	// dbName is validated by validDBName (alphanumeric + underscore only).
	if _, err := sqlDB.ExecContext(ctx, fmt.Sprintf(`CREATE DATABASE "%s"`, dbName)); err != nil {
		// Handle benign race if another replica created it concurrently.
		var recheck int
		if qErr := sqlDB.QueryRowContext(ctx, "SELECT 1 FROM pg_database WHERE datname = $1", dbName).Scan(&recheck); qErr == nil {
			return nil
		}
		return fmt.Errorf("create database %q: %w", dbName, err)
	}
	return nil
}

// OpenPostgres ensures the dedicated KMS database exists, opens a GORM pool,
// and optionally applies embedded Atlas SQL migrations.
func OpenPostgres(ctx context.Context, cfg Config) (*gorm.DB, error) {
	if err := EnsureDatabase(ctx, cfg); err != nil {
		return nil, err
	}
	dsn, err := cfg.DSN("")
	if err != nil {
		return nil, err
	}
	gdb, err := gorm.Open(postgres.Open(dsn), &gorm.Config{
		Logger: logger.Default.LogMode(logger.Warn),
	})
	if err != nil {
		return nil, fmt.Errorf("open kms postgres db: %w", err)
	}
	sqlDB, err := gdb.DB()
	if err != nil {
		return nil, err
	}
	sqlDB.SetMaxOpenConns(16)
	sqlDB.SetMaxIdleConns(4)
	sqlDB.SetConnMaxLifetime(30 * time.Minute)
	if err := sqlDB.PingContext(ctx); err != nil {
		_ = sqlDB.Close()
		return nil, fmt.Errorf("ping kms postgres db: %w", err)
	}
	if cfg.AutoMigrate {
		if err := ApplyMigrations(ctx, gdb); err != nil {
			_ = sqlDB.Close()
			return nil, fmt.Errorf("apply kms migrations: %w", err)
		}
	}
	return gdb, nil
}
