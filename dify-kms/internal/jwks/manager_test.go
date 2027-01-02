package jwks

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"math/big"
	"strings"
	"testing"
	"time"
)

func verifyES256WithJWKS(t *testing.T, token string, set JWKSet) (map[string]any, map[string]any) {
	t.Helper()
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		t.Fatalf("expected 3 JWT parts, got %d", len(parts))
	}
	headerBytes, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		t.Fatalf("decode header: %v", err)
	}
	payloadBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		t.Fatalf("decode payload: %v", err)
	}
	sigBytes, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		t.Fatalf("decode sig: %v", err)
	}
	if len(sigBytes) != 64 {
		t.Fatalf("expected 64-byte ES256 signature, got %d", len(sigBytes))
	}

	var header map[string]any
	if err := json.Unmarshal(headerBytes, &header); err != nil {
		t.Fatalf("unmarshal header: %v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal(payloadBytes, &payload); err != nil {
		t.Fatalf("unmarshal payload: %v", err)
	}
	kid, _ := header["kid"].(string)
	var matched *JWK
	for i := range set.Keys {
		if set.Keys[i].Kid == kid {
			matched = &set.Keys[i]
			break
		}
	}
	if matched == nil {
		t.Fatalf("kid %q not found in JWKS (%d keys)", kid, len(set.Keys))
	}
	xBytes, err := base64.RawURLEncoding.DecodeString(matched.X)
	if err != nil {
		t.Fatalf("decode x: %v", err)
	}
	yBytes, err := base64.RawURLEncoding.DecodeString(matched.Y)
	if err != nil {
		t.Fatalf("decode y: %v", err)
	}
	pub := &ecdsa.PublicKey{
		Curve: elliptic.P256(),
		X:     new(big.Int).SetBytes(xBytes),
		Y:     new(big.Int).SetBytes(yBytes),
	}
	digest := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	r := new(big.Int).SetBytes(sigBytes[:32])
	s := new(big.Int).SetBytes(sigBytes[32:])
	if !ecdsa.Verify(pub, digest[:], r, s) {
		t.Fatalf("ECDSA signature verification failed for kid %q", kid)
	}
	return header, payload
}

func TestSignAndVerifyES256(t *testing.T) {
	mgr, err := NewManager("dify-kms", 5*time.Minute, time.Hour)
	if err != nil {
		t.Fatalf("NewManager: %v", err)
	}
	resp, err := mgr.SignJWT(SignRequest{
		Aud:   "app-runtime",
		Sub:   "run:run-123",
		Scope: "run:execute",
		Claims: map[string]any{
			"run_id":    "run-123",
			"tenant_id": "tenant-1",
		},
	})
	if err != nil {
		t.Fatalf("SignJWT: %v", err)
	}
	header, payload := verifyES256WithJWKS(t, resp.Token, mgr.JWKS())
	if header["alg"] != "ES256" || header["kid"] != resp.KID {
		t.Fatalf("unexpected header: %#v", header)
	}
	if payload["iss"] != "dify-kms" || payload["aud"] != "app-runtime" || payload["run_id"] != "run-123" {
		t.Fatalf("unexpected payload: %#v", payload)
	}
}

func TestSignRejectsReservedClaimOverride(t *testing.T) {
	mgr, err := NewManager("dify-kms", 5*time.Minute, time.Hour)
	if err != nil {
		t.Fatalf("NewManager: %v", err)
	}
	_, err = mgr.SignJWT(SignRequest{
		Aud:    "app-runtime",
		Sub:    "run:1",
		Scope:  "run:execute",
		Claims: map[string]any{"iss": "evil"},
	})
	if err == nil {
		t.Fatal("expected reserved claim override to fail")
	}
}

func TestThreeStageZero401Rotation(t *testing.T) {
	mgr, err := NewManager("dify-kms", 5*time.Minute, time.Hour)
	if err != nil {
		t.Fatalf("NewManager: %v", err)
	}

	// Sign v1 token before rotation.
	v1Resp, err := mgr.SignJWT(SignRequest{Aud: "app-runtime", Sub: "run:1", Scope: "run:execute"})
	if err != nil {
		t.Fatalf("SignJWT v1: %v", err)
	}

	// Stage 1: PrePublish adds v2 to JWKS while still signing with v1.
	v2KID, err := mgr.PrePublish()
	if err != nil {
		t.Fatalf("PrePublish: %v", err)
	}
	if len(mgr.JWKS().Keys) != 2 {
		t.Fatalf("expected 2 keys in JWKS after PrePublish, got %d", len(mgr.JWKS().Keys))
	}
	stillV1, err := mgr.SignJWT(SignRequest{Aud: "app-runtime", Sub: "run:2", Scope: "run:execute"})
	if err != nil {
		t.Fatalf("SignJWT during stage 1: %v", err)
	}
	if stillV1.KID != v1Resp.KID {
		t.Fatalf("expected signing to stay on v1 (%s) during stage 1, got %s", v1Resp.KID, stillV1.KID)
	}

	// Stage 2: Activate switches signing to v2, v1 becomes VERIFY_ONLY (both verify!).
	if err := mgr.Activate(v2KID); err != nil {
		t.Fatalf("Activate: %v", err)
	}
	v2Resp, err := mgr.SignJWT(SignRequest{Aud: "app-runtime", Sub: "run:3", Scope: "run:execute"})
	if err != nil {
		t.Fatalf("SignJWT v2: %v", err)
	}
	if v2Resp.KID != v2KID {
		t.Fatalf("expected signing to switch to v2 (%s), got %s", v2KID, v2Resp.KID)
	}
	jwksStage2 := mgr.JWKS()
	verifyES256WithJWKS(t, v1Resp.Token, jwksStage2)
	verifyES256WithJWKS(t, v2Resp.Token, jwksStage2)

	// Stage 3: Retire removes v1 from JWKS; only v2 remains.
	if retired := mgr.RetireVerifyOnly(); retired != 1 {
		t.Fatalf("expected 1 retired key, got %d", retired)
	}
	jwksStage3 := mgr.JWKS()
	if len(jwksStage3.Keys) != 1 || jwksStage3.Keys[0].Kid != v2KID {
		t.Fatalf("expected only v2 in JWKS after retire, got %#v", jwksStage3.Keys)
	}
	verifyES256WithJWKS(t, v2Resp.Token, jwksStage3)
}

func TestStartRotationAsyncLifecycle(t *testing.T) {
	mgr, err := NewManager("dify-kms", 5*time.Minute, time.Hour)
	if err != nil {
		t.Fatalf("NewManager: %v", err)
	}
	v2KID, err := mgr.StartRotation(context.Background(), 20*time.Millisecond, 20*time.Millisecond)
	if err != nil {
		t.Fatalf("StartRotation: %v", err)
	}
	if _, err := mgr.StartRotation(context.Background(), 20*time.Millisecond, 20*time.Millisecond); err != ErrRotationInProgress {
		t.Fatalf("expected ErrRotationInProgress, got %v", err)
	}
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		set := mgr.JWKS()
		if len(set.Keys) == 1 && set.Keys[0].Kid == v2KID {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for rotation to finish; status=%#v", mgr.Status())
}
