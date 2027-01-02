package auth

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestK8sAPITokenReviewerSuccessAndDenied(t *testing.T) {
	var gotAuth string
	var gotAud []string
	var gotToken string

	fakeK8s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/apis/authentication.k8s.io/v1/tokenreviews" {
			http.NotFound(w, r)
			return
		}
		gotAuth = r.Header.Get("Authorization")
		var req tokenReviewRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			http.Error(w, "bad json", http.StatusBadRequest)
			return
		}
		gotAud = req.Spec.Audiences
		gotToken = req.Spec.Token
		w.Header().Set("Content-Type", "application/json")
		if req.Spec.Token == "valid-sa-jwt" {
			_, _ = w.Write([]byte(`{"status":{"authenticated":true,"user":{"username":"system:serviceaccount:dify:dify-api"}}}`))
			return
		}
		_, _ = w.Write([]byte(`{"status":{"authenticated":false,"error":"token expired"}}`))
	}))
	defer fakeK8s.Close()

	reviewer, err := NewK8sAPITokenReviewer(K8sReviewerConfig{
		APIServerURL:     fakeK8s.URL,
		ReviewerJWT:      "kms-reviewer-jwt",
		ExpectedAudience: "dify-kms",
		HTTPClient:       fakeK8s.Client(),
	})
	if err != nil {
		t.Fatalf("NewK8sAPITokenReviewer: %v", err)
	}

	store := NewStore(time.Hour)
	k8sAuth := NewK8sAuthenticator(reviewer, store, map[string]RolePolicy{
		"dify/dify-api": {
			Name:             "dify-api",
			AllowedAudiences: []string{"app-runtime"},
			AllowedScopes:    []string{"run:execute"},
			CanSignJWT:       true,
		},
	})

	sess, err := k8sAuth.Login(context.Background(), "valid-sa-jwt")
	if err != nil {
		t.Fatalf("Login valid-sa-jwt: %v", err)
	}
	if gotAuth != "Bearer kms-reviewer-jwt" || gotToken != "valid-sa-jwt" || len(gotAud) != 1 || gotAud[0] != "dify-kms" {
		t.Fatalf("unexpected tokenreview request: auth=%q token=%q aud=%v", gotAuth, gotToken, gotAud)
	}
	if sess.Role != "dify-api" || sess.AccessToken == "" {
		t.Fatalf("unexpected session: %#v", sess)
	}

	if _, err := k8sAuth.Login(context.Background(), "expired-sa-jwt"); err == nil {
		t.Fatal("expected unauthenticated SA token to fail")
	}
}
