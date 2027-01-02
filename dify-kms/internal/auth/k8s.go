package auth

import (
	"context"
	"errors"
)

var (
	ErrK8sNotConfigured = errors.New("kubernetes token review authentication is not configured")
	ErrK8sRoleUnmapped  = errors.New("service account is not mapped to any KMS role")
)

// K8sIdentity is the verified namespace and ServiceAccount extracted from a TokenReview response.
type K8sIdentity struct {
	Namespace      string
	ServiceAccount string
}

// TokenReviewer abstracts the Kubernetes authentication.k8s.io/v1 TokenReview API.
type TokenReviewer interface {
	Review(ctx context.Context, saToken string) (K8sIdentity, error)
}

// K8sAuthenticator exchanges a Kubernetes Projected ServiceAccount Token for a KMS session.
type K8sAuthenticator struct {
	reviewer TokenReviewer
	store    *Store
	bindings map[string]RolePolicy // key: "<namespace>/<serviceaccount>"
}

// NewK8sAuthenticator builds a Kubernetes TokenReview authenticator.
// Passing a nil reviewer keeps the /v1/auth/k8s/login endpoint reserved (returns ErrK8sNotConfigured).
func NewK8sAuthenticator(reviewer TokenReviewer, store *Store, bindings map[string]RolePolicy) *K8sAuthenticator {
	copied := make(map[string]RolePolicy, len(bindings))
	for k, v := range bindings {
		copied[k] = v
	}
	return &K8sAuthenticator{
		reviewer: reviewer,
		store:    store,
		bindings: copied,
	}
}

// Login verifies a Projected ServiceAccount Token and mints a role-bound KMS session.
func (k *K8sAuthenticator) Login(ctx context.Context, saToken string) (Session, error) {
	if k == nil || k.reviewer == nil {
		return Session{}, ErrK8sNotConfigured
	}
	if saToken == "" {
		return Session{}, ErrInvalidCredentials
	}
	id, err := k.reviewer.Review(ctx, saToken)
	if err != nil {
		return Session{}, ErrInvalidCredentials
	}
	policy, ok := k.bindings[id.Namespace+"/"+id.ServiceAccount]
	if !ok {
		return Session{}, ErrK8sRoleUnmapped
	}
	return k.store.IssueSessionForPolicy(policy)
}
