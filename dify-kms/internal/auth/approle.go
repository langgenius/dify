package auth

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"slices"
	"sync"
	"time"
)

var (
	ErrInvalidCredentials = errors.New("invalid credentials")
	ErrInvalidSession     = errors.New("invalid or expired session token")
	ErrForbidden          = errors.New("role policy denies requested action")
	ErrInvalidPolicy      = errors.New("invalid role policy")
)

const DefaultSessionTTL = time.Hour

// RolePolicy defines the least-privilege ACL bound to a service role.
type RolePolicy struct {
	Name             string   `json:"role_name"`
	AllowedAudiences []string `json:"allowed_audiences"`
	AllowedScopes    []string `json:"allowed_scopes"`
	CanSignJWT       bool     `json:"can_sign_jwt"`
	CanRotate        bool     `json:"can_rotate"`
}

// AllowsSign checks whether the role is permitted to sign a JWT for (aud, scope).
func (p RolePolicy) AllowsSign(aud, scope string) bool {
	if !p.CanSignJWT {
		return false
	}
	return matchList(p.AllowedAudiences, aud) && matchList(p.AllowedScopes, scope)
}

func matchList(allowed []string, target string) bool {
	if target == "" {
		return false
	}
	return slices.Contains(allowed, "*") || slices.Contains(allowed, target)
}

// Session represents a short-lived in-memory KMS_ACCESS_TOKEN.
type Session struct {
	AccessToken string `json:"access_token"`
	TokenType   string `json:"token_type"`
	ExpiresIn   int64  `json:"expires_in"`
	Role        string `json:"role"`
}

type appRoleRecord struct {
	roleID     string
	secretHash [32]byte
	policy     RolePolicy
}

type sessionRecord struct {
	policy    RolePolicy
	expiresAt time.Time
}

// Store manages AppRole credentials and KMS_ACCESS_TOKEN sessions (in-memory or DB-backed).
type Store struct {
	mu         sync.RWMutex
	sessionTTL time.Duration
	now        func() time.Time
	repo       Repository
	rolesByID  map[string]*appRoleRecord
	rolesByNm  map[string]*appRoleRecord
	sessions   map[[32]byte]sessionRecord
}

// NewStore creates an in-memory AppRole and session store.
func NewStore(sessionTTL time.Duration) *Store {
	return NewStoreWithRepository(sessionTTL, nil)
}

// NewStoreWithRepository creates an AppRole and session store backed by an optional Repository.
func NewStoreWithRepository(sessionTTL time.Duration, repo Repository) *Store {
	if sessionTTL <= 0 {
		sessionTTL = DefaultSessionTTL
	}
	return &Store{
		sessionTTL: sessionTTL,
		now:        func() time.Time { return time.Now().UTC() },
		repo:       repo,
		rolesByID:  make(map[string]*appRoleRecord),
		rolesByNm:  make(map[string]*appRoleRecord),
		sessions:   make(map[[32]byte]sessionRecord),
	}
}

// CreateOrRotateRole provisions or rotates an AppRole credential pair for policy.Name.
func (s *Store) CreateOrRotateRole(policy RolePolicy) (roleID, secretID string, err error) {
	if policy.Name == "" {
		return "", "", ErrInvalidPolicy
	}
	roleID, err = randomHex(16)
	if err != nil {
		return "", "", err
	}
	secretID, err = randomBase64URL(32)
	if err != nil {
		return "", "", err
	}
	if err := s.SeedRole(roleID, secretID, policy); err != nil {
		return "", "", err
	}
	return roleID, secretID, nil
}

// SeedRole registers an explicit (roleID, secretID) pair for policy.Name.
func (s *Store) SeedRole(roleID, secretID string, policy RolePolicy) error {
	if policy.Name == "" || roleID == "" || secretID == "" {
		return ErrInvalidPolicy
	}
	secretHash := sha256.Sum256([]byte(secretID))
	if s.repo != nil {
		if err := s.repo.UpsertAppRole(AppRoleRecord{
			RoleID:     roleID,
			SecretHash: secretHash,
			Policy:     policy,
		}); err != nil {
			return err
		}
	}
	rec := &appRoleRecord{
		roleID:     roleID,
		secretHash: secretHash,
		policy:     policy,
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if prev, ok := s.rolesByNm[policy.Name]; ok {
		delete(s.rolesByID, prev.roleID)
	}
	s.rolesByID[roleID] = rec
	s.rolesByNm[policy.Name] = rec
	return nil
}

// LoginAppRole validates (roleID, secretID) and returns a KMS_ACCESS_TOKEN.
func (s *Store) LoginAppRole(roleID, secretID string) (Session, error) {
	if roleID == "" || secretID == "" {
		return Session{}, ErrInvalidCredentials
	}
	var secretHash [32]byte
	var policy RolePolicy
	found := false

	if s.repo != nil {
		rec, err := s.repo.FindAppRoleByID(roleID)
		if err != nil {
			return Session{}, err
		}
		if rec != nil {
			secretHash = rec.SecretHash
			policy = rec.Policy
			found = true
		}
	} else {
		s.mu.RLock()
		rec := s.rolesByID[roleID]
		s.mu.RUnlock()
		if rec != nil {
			secretHash = rec.secretHash
			policy = rec.policy
			found = true
		}
	}
	if !found {
		return Session{}, ErrInvalidCredentials
	}
	candidate := sha256.Sum256([]byte(secretID))
	if subtle.ConstantTimeCompare(secretHash[:], candidate[:]) != 1 {
		return Session{}, ErrInvalidCredentials
	}
	return s.IssueSessionForPolicy(policy)
}

// IssueSessionForPolicy mints a new 256-bit KMS_ACCESS_TOKEN bound to policy.
func (s *Store) IssueSessionForPolicy(policy RolePolicy) (Session, error) {
	token, err := randomBase64URL(32)
	if err != nil {
		return Session{}, err
	}
	hash := sha256.Sum256([]byte(token))
	now := s.now()
	exp := now.Add(s.sessionTTL)

	if s.repo != nil {
		if err := s.repo.SaveSession(hash, SessionData{Policy: policy, ExpiresAt: exp}); err != nil {
			return Session{}, err
		}
	} else {
		s.mu.Lock()
		// Opportunistically prune expired sessions to keep memory bounded.
		if len(s.sessions) > 1024 {
			for k, v := range s.sessions {
				if !v.expiresAt.After(now) {
					delete(s.sessions, k)
				}
			}
		}
		s.sessions[hash] = sessionRecord{policy: policy, expiresAt: exp}
		s.mu.Unlock()
	}
	return Session{
		AccessToken: token,
		TokenType:   "Bearer",
		ExpiresIn:   int64(s.sessionTTL.Seconds()),
		Role:        policy.Name,
	}, nil
}

// AuthenticateSession validates a KMS_ACCESS_TOKEN and returns its bound RolePolicy.
func (s *Store) AuthenticateSession(accessToken string) (RolePolicy, error) {
	if accessToken == "" {
		return RolePolicy{}, ErrInvalidSession
	}
	hash := sha256.Sum256([]byte(accessToken))
	now := s.now()

	if s.repo != nil {
		rec, err := s.repo.FindSession(hash)
		if err != nil || rec == nil {
			return RolePolicy{}, ErrInvalidSession
		}
		if !rec.ExpiresAt.After(now) {
			_ = s.repo.DeleteSession(hash)
			return RolePolicy{}, ErrInvalidSession
		}
		return rec.Policy, nil
	}

	s.mu.RLock()
	rec, ok := s.sessions[hash]
	s.mu.RUnlock()
	if !ok {
		return RolePolicy{}, ErrInvalidSession
	}
	if !rec.expiresAt.After(now) {
		s.mu.Lock()
		delete(s.sessions, hash)
		s.mu.Unlock()
		return RolePolicy{}, ErrInvalidSession
	}
	return rec.policy, nil
}

func randomHex(nBytes int) (string, error) {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func randomBase64URL(nBytes int) (string, error) {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}
