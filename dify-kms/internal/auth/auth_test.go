package auth

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestAppRoleLoginAndACL(t *testing.T) {
	store := NewStore(time.Hour)
	policy := RolePolicy{
		Name:             "dify-api",
		AllowedAudiences: []string{"app-runtime"},
		AllowedScopes:    []string{"run:execute"},
		CanSignJWT:       true,
	}
	roleID, secretID, err := store.CreateOrRotateRole(policy)
	if err != nil {
		t.Fatalf("CreateOrRotateRole: %v", err)
	}

	if _, err := store.LoginAppRole(roleID, "wrong-secret"); !errors.Is(err, ErrInvalidCredentials) {
		t.Fatalf("expected ErrInvalidCredentials, got %v", err)
	}

	sess, err := store.LoginAppRole(roleID, secretID)
	if err != nil {
		t.Fatalf("LoginAppRole: %v", err)
	}
	if sess.AccessToken == "" || sess.Role != "dify-api" {
		t.Fatalf("unexpected session: %#v", sess)
	}

	got, err := store.AuthenticateSession(sess.AccessToken)
	if err != nil {
		t.Fatalf("AuthenticateSession: %v", err)
	}
	if !got.AllowsSign("app-runtime", "run:execute") {
		t.Fatal("expected policy to allow app-runtime / run:execute")
	}
	if got.AllowsSign("plugin-daemon", "run:execute") {
		t.Fatal("expected policy to deny unauthorized audience")
	}
}

func TestSessionExpiry(t *testing.T) {
	store := NewStore(time.Minute)
	now := time.Date(2027, 1, 2, 12, 0, 0, 0, time.UTC)
	store.now = func() time.Time { return now }

	sess, err := store.IssueSessionForPolicy(RolePolicy{Name: "api", CanSignJWT: true})
	if err != nil {
		t.Fatalf("IssueSessionForPolicy: %v", err)
	}
	if _, err := store.AuthenticateSession(sess.AccessToken); err != nil {
		t.Fatalf("expected valid session before expiry: %v", err)
	}
	now = now.Add(2 * time.Minute)
	if _, err := store.AuthenticateSession(sess.AccessToken); !errors.Is(err, ErrInvalidSession) {
		t.Fatalf("expected ErrInvalidSession after expiry, got %v", err)
	}
}

type stubReviewer struct {
	id  K8sIdentity
	err error
}

func (s stubReviewer) Review(_ context.Context, _ string) (K8sIdentity, error) {
	return s.id, s.err
}

func TestK8sAuthenticator(t *testing.T) {
	store := NewStore(time.Hour)
	unconfigured := NewK8sAuthenticator(nil, store, nil)
	if _, err := unconfigured.Login(context.Background(), "token"); !errors.Is(err, ErrK8sNotConfigured) {
		t.Fatalf("expected ErrK8sNotConfigured, got %v", err)
	}

	k8sAuth := NewK8sAuthenticator(
		stubReviewer{id: K8sIdentity{Namespace: "dify", ServiceAccount: "dify-api"}},
		store,
		map[string]RolePolicy{
			"dify/dify-api": {Name: "dify-api", AllowedAudiences: []string{"app-runtime"}, AllowedScopes: []string{"run:execute"}, CanSignJWT: true},
		},
	)
	sess, err := k8sAuth.Login(context.Background(), "sa-jwt")
	if err != nil {
		t.Fatalf("k8s Login: %v", err)
	}
	if sess.Role != "dify-api" {
		t.Fatalf("unexpected role: %s", sess.Role)
	}
}
