package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"flag"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/langgenius/dify/dify-kms/internal/auth"
	"github.com/langgenius/dify/dify-kms/internal/db"
	"github.com/langgenius/dify/dify-kms/internal/jwks"
	"github.com/langgenius/dify/dify-kms/internal/server"
)

type seedRole struct {
	RoleID           string   `json:"role_id"`
	SecretID         string   `json:"secret_id"`
	Name             string   `json:"role_name"`
	AllowedAudiences []string `json:"allowed_audiences"`
	AllowedScopes    []string `json:"allowed_scopes"`
	CanSignJWT       bool     `json:"can_sign_jwt"`
	CanRotate        bool     `json:"can_rotate"`
}

type k8sRoleBinding struct {
	Namespace        string   `json:"namespace"`
	ServiceAccount   string   `json:"service_account"`
	RoleName         string   `json:"role_name"`
	AllowedAudiences []string `json:"allowed_audiences"`
	AllowedScopes    []string `json:"allowed_scopes"`
	CanSignJWT       bool     `json:"can_sign_jwt"`
	CanRotate        bool     `json:"can_rotate"`
}

func main() {
	listen := flag.String("listen", envOrDefault("KMS_LISTEN_ADDR", "0.0.0.0"), "bind address")
	port := flag.Int("port", envIntOrDefault("KMS_PORT", 8443), "HTTP(S) listen port")
	issuer := flag.String("issuer", envOrDefault("KMS_ISSUER", "dify-kms"), "JWT issuer claim (iss)")
	tlsCert := flag.String("tls-cert", os.Getenv("KMS_TLS_CERT"), "optional TLS certificate PEM path")
	tlsKey := flag.String("tls-key", os.Getenv("KMS_TLS_KEY"), "optional TLS private key PEM path")
	defaultTTL := flag.Duration("default-jwt-ttl", envDurationOrDefault("KMS_DEFAULT_JWT_TTL", 15*time.Minute), "default JWT TTL")
	maxTTL := flag.Duration("max-jwt-ttl", envDurationOrDefault("KMS_MAX_JWT_TTL", time.Hour), "maximum JWT TTL")
	sessionTTL := flag.Duration("session-ttl", envDurationOrDefault("KMS_SESSION_TTL", time.Hour), "KMS_ACCESS_TOKEN session TTL")
	rotateInterval := flag.Duration("rotate-interval", envDurationOrDefault("KMS_ROTATE_INTERVAL", 24*time.Hour), "automatic ES256 key rotation interval (0 disables)")
	prePublishWait := flag.Duration("pre-publish-wait", envDurationOrDefault("KMS_PRE_PUBLISH_WAIT", 30*time.Second), "Stage 1->2 wait window before activating new signing key")
	retireWait := flag.Duration("retire-wait", envDurationOrDefault("KMS_RETIRE_WAIT", time.Hour), "Stage 2->3 wait window before removing VERIFY_ONLY key")
	autoMigrate := flag.Bool("auto-migrate", envBoolOrDefault("KMS_AUTO_MIGRATE", true), "apply embedded Atlas SQL migrations on startup when PostgreSQL is configured")
	flag.Parse()

	if bool(*tlsCert != "") != bool(*tlsKey != "") {
		log.Fatal("both -tls-cert and -tls-key must be set together")
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	dbCfg := db.Config{
		DatabaseURL: os.Getenv("KMS_DATABASE_URL"),
		Host:        os.Getenv("KMS_DB_HOST"),
		Port:        envIntOrDefault("KMS_DB_PORT", 5432),
		User:        envOrDefault("KMS_DB_USER", "postgres"),
		Password:    os.Getenv("KMS_DB_PASSWORD"),
		DBName:      envOrDefault("KMS_DB_NAME", "dify_kms"),
		SSLMode:     envOrDefault("KMS_DB_SSLMODE", "disable"),
		AutoMigrate: *autoMigrate,
	}

	var keyStore jwks.KeyStore
	var authRepo auth.Repository
	if dbCfg.Enabled() {
		masterCipher, err := db.NewMasterCipher(os.Getenv("KMS_MASTER_KEY"))
		if err != nil {
			log.Fatalf("init master cipher: %v", err)
		}
		gdb, err := db.OpenPostgres(ctx, dbCfg)
		if err != nil {
			log.Fatalf("open postgres: %v", err)
		}
		if sqlDB, err := gdb.DB(); err == nil {
			defer sqlDB.Close()
		}
		ks, err := db.NewGormKeyStore(gdb, masterCipher)
		if err != nil {
			log.Fatalf("init gorm key store: %v", err)
		}
		ar, err := db.NewGormAuthRepository(gdb)
		if err != nil {
			log.Fatalf("init gorm auth repository: %v", err)
		}
		keyStore = ks
		authRepo = ar
		dbName, _ := dbCfg.ResolvedDBName()
		log.Printf("dify-kms connected to PostgreSQL database %q", dbName)
	}

	mgr, err := jwks.NewManagerWithStore(*issuer, *defaultTTL, *maxTTL, keyStore)
	if err != nil {
		log.Fatalf("init jwks manager: %v", err)
	}
	store := auth.NewStoreWithRepository(*sessionTTL, authRepo)

	// Optional static AppRole seeding for local dev / tests.
	if raw := os.Getenv("KMS_APPROLE_SEEDS"); raw != "" {
		var seeds []seedRole
		if err := json.Unmarshal([]byte(raw), &seeds); err != nil {
			log.Fatalf("parse KMS_APPROLE_SEEDS: %v", err)
		}
		for _, s := range seeds {
			err := store.SeedRole(s.RoleID, s.SecretID, auth.RolePolicy{
				Name:             s.Name,
				AllowedAudiences: s.AllowedAudiences,
				AllowedScopes:    s.AllowedScopes,
				CanSignJWT:       s.CanSignJWT,
				CanRotate:        s.CanRotate,
			})
			if err != nil {
				log.Fatalf("seed approle %q: %v", s.Name, err)
			}
		}
	}

	bootstrapToken := os.Getenv("KMS_BOOTSTRAP_TOKEN")
	k8sAuth, err := initK8sAuthenticator(store)
	if err != nil {
		log.Fatalf("init k8s authenticator: %v", err)
	}
	handler := server.New(mgr, store, k8sAuth, server.Config{
		BootstrapToken: bootstrapToken,
		PrePublishWait: *prePublishWait,
		RetireWait:     *retireWait,
	})

	mgr.StartAutoRotate(ctx, *rotateInterval, *prePublishWait, *retireWait)

	addr := net.JoinHostPort(*listen, strconv.Itoa(*port))
	httpServer := &http.Server{
		Addr:              addr,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      15 * time.Second,
		IdleTimeout:       60 * time.Second,
		TLSConfig: &tls.Config{
			MinVersion: tls.VersionTLS12,
		},
	}

	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = httpServer.Shutdown(shutdownCtx)
	}()

	log.Printf("dify-kms listening on %s (issuer=%s, tls=%v)", addr, *issuer, *tlsCert != "")
	if *tlsCert != "" {
		err = httpServer.ListenAndServeTLS(*tlsCert, *tlsKey)
	} else {
		err = httpServer.ListenAndServe()
	}
	if err != nil && err != http.ErrServerClosed {
		log.Fatalf("server error: %v", err)
	}
}

func envOrDefault(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func envIntOrDefault(key string, fallback int) int {
	if v := os.Getenv(key); v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return fallback
}

func envDurationOrDefault(key string, fallback time.Duration) time.Duration {
	if v := os.Getenv(key); v != "" {
		if d, err := time.ParseDuration(v); err == nil {
			return d
		}
	}
	return fallback
}

func initK8sAuthenticator(store *auth.Store) (*auth.K8sAuthenticator, error) {
	enabled := envBoolOrDefault("KMS_K8S_AUTH_ENABLED", os.Getenv("KMS_K8S_ROLE_BINDINGS") != "")
	if !enabled {
		return auth.NewK8sAuthenticator(nil, store, nil), nil
	}
	reviewer, err := auth.NewK8sAPITokenReviewer(auth.K8sReviewerConfig{
		APIServerURL:     os.Getenv("KMS_K8S_API_URL"),
		ReviewerJWTPath:  os.Getenv("KMS_K8S_REVIEWER_JWT_PATH"),
		CACertPath:       os.Getenv("KMS_K8S_CA_CERT"),
		ExpectedAudience: envOrDefault("KMS_K8S_AUDIENCE", "dify-kms"),
	})
	if err != nil {
		return nil, err
	}
	bindings := make(map[string]auth.RolePolicy)
	if raw := os.Getenv("KMS_K8S_ROLE_BINDINGS"); raw != "" {
		var list []k8sRoleBinding
		if err := json.Unmarshal([]byte(raw), &list); err != nil {
			return nil, err
		}
		for _, b := range list {
			name := b.RoleName
			if name == "" {
				name = b.ServiceAccount
			}
			bindings[b.Namespace+"/"+b.ServiceAccount] = auth.RolePolicy{
				Name:             name,
				AllowedAudiences: b.AllowedAudiences,
				AllowedScopes:    b.AllowedScopes,
				CanSignJWT:       b.CanSignJWT,
				CanRotate:        b.CanRotate,
			}
		}
	}
	log.Printf("dify-kms enabled Kubernetes TokenReview authentication (%d role bindings)", len(bindings))
	return auth.NewK8sAuthenticator(reviewer, store, bindings), nil
}

func envBoolOrDefault(key string, fallback bool) bool {
	if v := os.Getenv(key); v != "" {
		if b, err := strconv.ParseBool(v); err == nil {
			return b
		}
	}
	return fallback
}
