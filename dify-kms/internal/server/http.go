package server

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/langgenius/dify/dify-kms/internal/auth"
	"github.com/langgenius/dify/dify-kms/internal/jwks"
)

const (
	maxBodyBytes          = 64 << 10
	bootstrapTokenHeader  = "X-KMS-Bootstrap-Token"
	defaultPrePublishWait = 30 * time.Second
	defaultRetireWait     = 15 * time.Minute
)

// Config configures the HTTP API surface of dify-kms.
type Config struct {
	BootstrapToken string
	PrePublishWait time.Duration
	RetireWait     time.Duration
}

// Server exposes the dify-kms HTTP API.
type Server struct {
	jwks           *jwks.Manager
	authStore      *auth.Store
	k8sAuth        *auth.K8sAuthenticator
	bootstrapToken string
	prePublishWait time.Duration
	retireWait     time.Duration
	mux            *http.ServeMux
}

// New constructs a Server with all routes registered.
func New(mgr *jwks.Manager, store *auth.Store, k8sAuth *auth.K8sAuthenticator, cfg Config) *Server {
	prePublish := cfg.PrePublishWait
	if prePublish == 0 {
		prePublish = defaultPrePublishWait
	}
	retire := cfg.RetireWait
	if retire == 0 {
		retire = defaultRetireWait
	}
	s := &Server{
		jwks:           mgr,
		authStore:      store,
		k8sAuth:        k8sAuth,
		bootstrapToken: cfg.BootstrapToken,
		prePublishWait: prePublish,
		retireWait:     retire,
		mux:            http.NewServeMux(),
	}
	s.mux.HandleFunc("GET /healthz", s.handleHealthz)
	s.mux.HandleFunc("GET /.well-known/jwks.json", s.handleJWKS)
	s.mux.HandleFunc("POST /v1/auth/approle/login", s.handleAppRoleLogin)
	s.mux.HandleFunc("POST /v1/auth/approle/roles", s.handleProvisionRole)
	s.mux.HandleFunc("POST /v1/auth/k8s/login", s.handleK8sLogin)
	s.mux.HandleFunc("POST /v1/jwt/sign", s.handleSignJWT)
	s.mux.HandleFunc("POST /v1/keys/rotate", s.handleRotateKeys)
	return s
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.mux.ServeHTTP(w, r)
}

func (s *Server) handleHealthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (s *Server) handleJWKS(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Cache-Control", "public, max-age=60")
	writeJSON(w, http.StatusOK, s.jwks.JWKS())
}

func (s *Server) handleAppRoleLogin(w http.ResponseWriter, r *http.Request) {
	var req struct {
		RoleID   string `json:"role_id"`
		SecretID string `json:"secret_id"`
	}
	if err := decodeJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}
	session, err := s.authStore.LoginAppRole(req.RoleID, req.SecretID)
	if err != nil {
		writeError(w, http.StatusUnauthorized, "invalid approle credentials")
		return
	}
	writeJSON(w, http.StatusOK, session)
}

func (s *Server) handleProvisionRole(w http.ResponseWriter, r *http.Request) {
	if !s.validBootstrapToken(r) {
		writeError(w, http.StatusUnauthorized, "invalid bootstrap token")
		return
	}
	var policy auth.RolePolicy
	if err := decodeJSON(r, &policy); err != nil {
		writeError(w, http.StatusBadRequest, "invalid role policy")
		return
	}
	roleID, secretID, err := s.authStore.CreateOrRotateRole(policy)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{
		"role_name": policy.Name,
		"role_id":   roleID,
		"secret_id": secretID,
	})
}

func (s *Server) handleK8sLogin(w http.ResponseWriter, r *http.Request) {
	var req struct {
		JWT string `json:"jwt"`
	}
	if err := decodeJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}
	session, err := s.k8sAuth.Login(r.Context(), req.JWT)
	if err != nil {
		switch {
		case errors.Is(err, auth.ErrK8sNotConfigured):
			writeError(w, http.StatusNotImplemented, err.Error())
		case errors.Is(err, auth.ErrK8sRoleUnmapped):
			writeError(w, http.StatusForbidden, err.Error())
		default:
			writeError(w, http.StatusUnauthorized, "invalid service account token")
		}
		return
	}
	writeJSON(w, http.StatusOK, session)
}

func (s *Server) handleSignJWT(w http.ResponseWriter, r *http.Request) {
	policy, ok := s.authenticateBearer(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "invalid or expired kms access token")
		return
	}
	var req jwks.SignRequest
	if err := decodeJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid sign request")
		return
	}
	if !policy.AllowsSign(req.Aud, req.Scope) {
		writeError(w, http.StatusForbidden, "role is not authorized for requested audience or scope")
		return
	}
	resp, err := s.jwks.SignJWT(req)
	if err != nil {
		if errors.Is(err, jwks.ErrInvalidSignRequest) {
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}
		writeError(w, http.StatusInternalServerError, "failed to sign jwt")
		return
	}
	writeJSON(w, http.StatusOK, resp)
}

func (s *Server) handleRotateKeys(w http.ResponseWriter, r *http.Request) {
	authorized := s.validBootstrapToken(r)
	if !authorized {
		policy, ok := s.authenticateBearer(r)
		if !ok {
			writeError(w, http.StatusUnauthorized, "authentication required")
			return
		}
		if !policy.CanRotate {
			writeError(w, http.StatusForbidden, "role is not authorized to rotate keys")
			return
		}
	}
	var req struct {
		PrePublishSeconds *int64 `json:"pre_publish_seconds,omitempty"`
		RetireSeconds     *int64 `json:"retire_seconds,omitempty"`
	}
	if r.Body != nil {
		_ = decodeJSON(r, &req)
	}
	prePublish := s.prePublishWait
	if req.PrePublishSeconds != nil && *req.PrePublishSeconds >= 0 {
		prePublish = time.Duration(*req.PrePublishSeconds) * time.Second
	}
	retire := s.retireWait
	if req.RetireSeconds != nil && *req.RetireSeconds >= 0 {
		retire = time.Duration(*req.RetireSeconds) * time.Second
	}
	kid, err := s.jwks.StartRotation(context.Background(), prePublish, retire)
	if err != nil {
		if errors.Is(err, jwks.ErrRotationInProgress) {
			writeError(w, http.StatusConflict, err.Error())
			return
		}
		writeError(w, http.StatusInternalServerError, "failed to start key rotation")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{
		"status":         "pre_published",
		"next_kid":       kid,
		"keys":           s.jwks.Status(),
		"pre_publish_ms": prePublish.Milliseconds(),
		"retire_ms":      retire.Milliseconds(),
	})
}

func (s *Server) authenticateBearer(r *http.Request) (auth.RolePolicy, bool) {
	raw := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(raw) <= len(prefix) || !strings.EqualFold(raw[:len(prefix)], prefix) {
		return auth.RolePolicy{}, false
	}
	policy, err := s.authStore.AuthenticateSession(strings.TrimSpace(raw[len(prefix):]))
	if err != nil {
		return auth.RolePolicy{}, false
	}
	return policy, true
}

func (s *Server) validBootstrapToken(r *http.Request) bool {
	if s.bootstrapToken == "" {
		return false
	}
	provided := r.Header.Get(bootstrapTokenHeader)
	if provided == "" {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(s.bootstrapToken), []byte(provided)) == 1
}

func decodeJSON(r *http.Request, dst any) error {
	defer r.Body.Close()
	dec := json.NewDecoder(io.LimitReader(r.Body, maxBodyBytes))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return err
	}
	if err := dec.Decode(&struct{}{}); err != io.EOF {
		return errors.New("unexpected trailing data")
	}
	return nil
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}
