package server

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/langgenius/dify/dify-kms/internal/auth"
	"github.com/langgenius/dify/dify-kms/internal/jwks"
)

func TestHTTPFlowProvisionLoginSignAndJWKS(t *testing.T) {
	mgr, err := jwks.NewManager("dify-kms", 5*time.Minute, time.Hour)
	if err != nil {
		t.Fatalf("NewManager: %v", err)
	}
	store := auth.NewStore(time.Hour)
	k8sAuth := auth.NewK8sAuthenticator(nil, store, nil)
	srv := New(mgr, store, k8sAuth, Config{
		BootstrapToken: "boot-secret",
		PrePublishWait: 10 * time.Millisecond,
		RetireWait:     10 * time.Millisecond,
	})

	// 1. Healthz
	rec := httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("healthz status = %d", rec.Code)
	}

	// 2. Provision AppRole with bootstrap token
	roleBody := `{"role_name":"dify-api","allowed_audiences":["app-runtime"],"allowed_scopes":["run:execute"],"can_sign_jwt":true}`
	req := httptest.NewRequest(http.MethodPost, "/v1/auth/approle/roles", bytes.NewBufferString(roleBody))
	req.Header.Set("X-KMS-Bootstrap-Token", "boot-secret")
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("provision status = %d body=%s", rec.Code, rec.Body.String())
	}
	var creds struct {
		RoleID   string `json:"role_id"`
		SecretID string `json:"secret_id"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &creds); err != nil {
		t.Fatalf("decode creds: %v", err)
	}

	// 3. AppRole login
	loginBody, _ := json.Marshal(map[string]string{"role_id": creds.RoleID, "secret_id": creds.SecretID})
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/v1/auth/approle/login", bytes.NewReader(loginBody)))
	if rec.Code != http.StatusOK {
		t.Fatalf("login status = %d body=%s", rec.Code, rec.Body.String())
	}
	var sess auth.Session
	if err := json.Unmarshal(rec.Body.Bytes(), &sess); err != nil {
		t.Fatalf("decode session: %v", err)
	}

	// 4. Sign JWT (allowed audience/scope)
	signBody := `{"aud":"app-runtime","sub":"run:abc","scope":"run:execute","claims":{"run_id":"abc"}}`
	req = httptest.NewRequest(http.MethodPost, "/v1/jwt/sign", bytes.NewBufferString(signBody))
	req.Header.Set("Authorization", "Bearer "+sess.AccessToken)
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("sign status = %d body=%s", rec.Code, rec.Body.String())
	}
	var signed jwks.SignResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &signed); err != nil {
		t.Fatalf("decode sign resp: %v", err)
	}
	if signed.Token == "" || signed.KID == "" {
		t.Fatalf("empty token or kid: %#v", signed)
	}

	// 5. Sign JWT denied for unauthorized audience
	deniedBody := `{"aud":"other-service","sub":"run:abc","scope":"run:execute"}`
	req = httptest.NewRequest(http.MethodPost, "/v1/jwt/sign", bytes.NewBufferString(deniedBody))
	req.Header.Set("Authorization", "Bearer "+sess.AccessToken)
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for unauthorized audience, got %d", rec.Code)
	}

	// 6. JWKS endpoint returns public key
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/.well-known/jwks.json", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("jwks status = %d", rec.Code)
	}
	var set jwks.JWKSet
	if err := json.Unmarshal(rec.Body.Bytes(), &set); err != nil {
		t.Fatalf("decode jwks: %v", err)
	}
	if len(set.Keys) != 1 || set.Keys[0].Kid != signed.KID {
		t.Fatalf("unexpected jwks: %#v", set)
	}

	// 7. Reserved K8s login returns 501 when unconfigured
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/v1/auth/k8s/login", bytes.NewBufferString(`{"jwt":"x"}`)))
	if rec.Code != http.StatusNotImplemented {
		t.Fatalf("expected 501 for unconfigured k8s login, got %d", rec.Code)
	}

	// 8. Rotate keys via bootstrap token
	req = httptest.NewRequest(http.MethodPost, "/v1/keys/rotate", bytes.NewBufferString(`{}`))
	req.Header.Set("X-KMS-Bootstrap-Token", "boot-secret")
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, req)
	if rec.Code != http.StatusAccepted {
		t.Fatalf("rotate status = %d body=%s", rec.Code, rec.Body.String())
	}
}
