package jwks

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"sync"
	"time"
)

// KeyState tracks a signing key through the 3-stage Zero-401 rotation lifecycle.
type KeyState string

const (
	StatePrePublish KeyState = "PRE_PUBLISH"
	StateActive     KeyState = "ACTIVE"
	StateVerifyOnly KeyState = "VERIFY_ONLY"
	StateRetired    KeyState = "RETIRED"
)

var (
	ErrNoActiveKey        = errors.New("no active signing key")
	ErrRotationInProgress = errors.New("key rotation already in progress")
	ErrInvalidSignRequest = errors.New("invalid jwt sign request")
	ErrInvalidToken       = errors.New("invalid jwt")
)

var reservedClaims = map[string]struct{}{
	"iss":   {},
	"sub":   {},
	"aud":   {},
	"exp":   {},
	"nbf":   {},
	"iat":   {},
	"jti":   {},
	"scope": {},
}

// JWK represents an RFC 7517 public EC JWK for ES256 verification.
type JWK struct {
	Kty string `json:"kty"`
	Crv string `json:"crv"`
	Alg string `json:"alg"`
	Use string `json:"use"`
	Kid string `json:"kid"`
	X   string `json:"x"`
	Y   string `json:"y"`
}

// JWKSet is the RFC 7517 /.well-known/jwks.json response body.
type JWKSet struct {
	Keys []JWK `json:"keys"`
}

// KeyEntry holds a generated P-256 keypair and its lifecycle state.
type KeyEntry struct {
	KID         string
	PrivateKey  *ecdsa.PrivateKey
	State       KeyState
	CreatedAt   time.Time
	ActivatedAt time.Time
	RetiredAt   time.Time
}

// SignRequest describes an internal JWT signing request.
type SignRequest struct {
	Aud        string         `json:"aud"`
	Sub        string         `json:"sub"`
	Scope      string         `json:"scope"`
	TTLSeconds int64          `json:"ttl_seconds,omitempty"`
	Claims     map[string]any `json:"claims,omitempty"`
}

// SignResponse returns the signed ES256 JWT and metadata.
type SignResponse struct {
	Token     string `json:"token"`
	KID       string `json:"kid"`
	ExpiresAt int64  `json:"expires_at"`
}

// KeyStatus reports non-secret metadata for key inspection and diagnostics.
type KeyStatus struct {
	KID       string    `json:"kid"`
	State     KeyState  `json:"state"`
	CreatedAt time.Time `json:"created_at"`
}

// Manager owns the ES256 key ring and Zero-401 rotation state machine.
type Manager struct {
	mu         sync.RWMutex
	issuer     string
	defaultTTL time.Duration
	maxTTL     time.Duration
	now        func() time.Time
	store      KeyStore
	keys       []*KeyEntry
	rotating   bool
}

// NewManager initializes an in-memory Manager with one ACTIVE ES256 (P-256) key.
func NewManager(issuer string, defaultTTL, maxTTL time.Duration) (*Manager, error) {
	return NewManagerWithStore(issuer, defaultTTL, maxTTL, nil)
}

// NewManagerWithStore initializes a Manager backed by an optional KeyStore (e.g. GORM/PostgreSQL).
// Existing non-retired keys are loaded on startup; if no ACTIVE key exists, a fresh key is generated and persisted.
func NewManagerWithStore(issuer string, defaultTTL, maxTTL time.Duration, store KeyStore) (*Manager, error) {
	if issuer == "" {
		return nil, errors.New("issuer must be nonempty")
	}
	if defaultTTL <= 0 {
		defaultTTL = 5 * time.Minute
	}
	if maxTTL <= 0 {
		maxTTL = time.Hour
	}
	if defaultTTL > maxTTL {
		return nil, errors.New("defaultTTL must not exceed maxTTL")
	}
	m := &Manager{
		issuer:     issuer,
		defaultTTL: defaultTTL,
		maxTTL:     maxTTL,
		now:        func() time.Time { return time.Now().UTC() },
		store:      store,
	}
	if store != nil {
		loaded, err := store.LoadActiveRing()
		if err != nil {
			return nil, fmt.Errorf("load persisted key ring: %w", err)
		}
		m.keys = loaded
	}
	hasActive := false
	for _, k := range m.keys {
		if k.State == StateActive {
			hasActive = true
			break
		}
	}
	if !hasActive {
		entry, err := m.generateKey(StateActive)
		if err != nil {
			return nil, err
		}
		entry.ActivatedAt = entry.CreatedAt
		if store != nil {
			if err := store.SaveKey(entry); err != nil {
				return nil, fmt.Errorf("persist initial active key: %w", err)
			}
		}
		m.keys = append(m.keys, entry)
	}
	return m, nil
}

func (m *Manager) generateKey(state KeyState) (*KeyEntry, error) {
	priv, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, fmt.Errorf("generate P-256 key: %w", err)
	}
	kid, err := computeKID(&priv.PublicKey)
	if err != nil {
		return nil, err
	}
	return &KeyEntry{
		KID:        kid,
		PrivateKey: priv,
		State:      state,
		CreatedAt:  m.now(),
	}, nil
}

func computeKID(pub *ecdsa.PublicKey) (string, error) {
	xBytes, yBytes := padP256Coord(pub.X), padP256Coord(pub.Y)
	var nonce [8]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return "", err
	}
	h := sha256.New()
	h.Write(xBytes)
	h.Write(yBytes)
	h.Write(nonce[:])
	sum := h.Sum(nil)
	return "es256-" + base64.RawURLEncoding.EncodeToString(sum[:12]), nil
}

func padP256Coord(v *big.Int) []byte {
	out := make([]byte, 32)
	b := v.Bytes()
	copy(out[32-len(b):], b)
	return out
}

// PublicJWKFromKey builds an RFC 7517 public EC JWK for an ES256 key.
func PublicJWKFromKey(kid string, pub *ecdsa.PublicKey) JWK {
	return JWK{
		Kty: "EC",
		Crv: "P-256",
		Alg: "ES256",
		Use: "sig",
		Kid: kid,
		X:   base64.RawURLEncoding.EncodeToString(padP256Coord(pub.X)),
		Y:   base64.RawURLEncoding.EncodeToString(padP256Coord(pub.Y)),
	}
}

func toJWK(entry *KeyEntry) JWK {
	return PublicJWKFromKey(entry.KID, &entry.PrivateKey.PublicKey)
}

// JWKS returns all public keys that verifiers should currently accept (PRE_PUBLISH, ACTIVE, VERIFY_ONLY).
func (m *Manager) JWKS() JWKSet {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := JWKSet{Keys: make([]JWK, 0, len(m.keys))}
	for _, k := range m.keys {
		if k.State == StatePrePublish || k.State == StateActive || k.State == StateVerifyOnly {
			out.Keys = append(out.Keys, toJWK(k))
		}
	}
	return out
}

// Status returns non-secret metadata for all tracked keys.
func (m *Manager) Status() []KeyStatus {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]KeyStatus, 0, len(m.keys))
	for _, k := range m.keys {
		out = append(out, KeyStatus{KID: k.KID, State: k.State, CreatedAt: k.CreatedAt})
	}
	return out
}

// SignJWT signs a short-lived ES256 JWT using the current ACTIVE key.
func (m *Manager) SignJWT(req SignRequest) (SignResponse, error) {
	if req.Aud == "" || req.Sub == "" || req.Scope == "" {
		return SignResponse{}, fmt.Errorf("%w: aud, sub, and scope are required", ErrInvalidSignRequest)
	}
	for k := range req.Claims {
		if _, reserved := reservedClaims[k]; reserved {
			return SignResponse{}, fmt.Errorf("%w: claim %q is reserved", ErrInvalidSignRequest, k)
		}
	}
	ttl := m.defaultTTL
	if req.TTLSeconds > 0 {
		ttl = time.Duration(req.TTLSeconds) * time.Second
	} else if req.TTLSeconds < 0 {
		return SignResponse{}, fmt.Errorf("%w: ttl_seconds must be positive", ErrInvalidSignRequest)
	}
	if ttl > m.maxTTL {
		return SignResponse{}, fmt.Errorf("%w: ttl_seconds exceeds maximum %d", ErrInvalidSignRequest, int64(m.maxTTL.Seconds()))
	}

	m.mu.RLock()
	var active *KeyEntry
	for _, k := range m.keys {
		if k.State == StateActive {
			active = k
			break
		}
	}
	m.mu.RUnlock()
	if active == nil {
		return SignResponse{}, ErrNoActiveKey
	}

	now := m.now()
	exp := now.Add(ttl)
	var jtiBytes [16]byte
	if _, err := rand.Read(jtiBytes[:]); err != nil {
		return SignResponse{}, err
	}

	payload := make(map[string]any, len(req.Claims)+8)
	for k, v := range req.Claims {
		payload[k] = v
	}
	payload["iss"] = m.issuer
	payload["sub"] = req.Sub
	payload["aud"] = req.Aud
	payload["scope"] = req.Scope
	payload["iat"] = now.Unix()
	payload["nbf"] = now.Unix()
	payload["exp"] = exp.Unix()
	payload["jti"] = base64.RawURLEncoding.EncodeToString(jtiBytes[:])

	headerBytes, err := json.Marshal(map[string]string{
		"alg": "ES256",
		"typ": "JWT",
		"kid": active.KID,
	})
	if err != nil {
		return SignResponse{}, err
	}
	payloadBytes, err := json.Marshal(payload)
	if err != nil {
		return SignResponse{}, err
	}

	signingInput := base64.RawURLEncoding.EncodeToString(headerBytes) + "." + base64.RawURLEncoding.EncodeToString(payloadBytes)
	digest := sha256.Sum256([]byte(signingInput))
	r, s, err := ecdsa.Sign(rand.Reader, active.PrivateKey, digest[:])
	if err != nil {
		return SignResponse{}, err
	}
	sig := make([]byte, 64)
	rBytes, sBytes := r.Bytes(), s.Bytes()
	copy(sig[32-len(rBytes):32], rBytes)
	copy(sig[64-len(sBytes):64], sBytes)

	token := signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
	return SignResponse{
		Token:     token,
		KID:       active.KID,
		ExpiresAt: exp.Unix(),
	}, nil
}

// PrePublish executes Stage 1 of Zero-401 rotation: generates a new P-256 key in PRE_PUBLISH state.
// JWKS immediately exposes both the active key and the new key; signing still uses the active key.
func (m *Manager) PrePublish() (string, error) {
	entry, err := m.generateKey(StatePrePublish)
	if err != nil {
		return "", err
	}
	if m.store != nil {
		if err := m.store.SaveKey(entry); err != nil {
			return "", fmt.Errorf("persist pre-published key: %w", err)
		}
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	m.keys = append(m.keys, entry)
	return entry.KID, nil
}

// Activate executes Stage 2 of Zero-401 rotation: switches signing to kid (PRE_PUBLISH -> ACTIVE)
// and demotes any previously ACTIVE key to VERIFY_ONLY so in-flight tokens keep verifying.
func (m *Manager) Activate(kid string) error {
	now := m.now()
	if m.store != nil {
		if err := m.store.ActivateKey(kid, now); err != nil {
			return err
		}
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	var target *KeyEntry
	for _, k := range m.keys {
		if k.KID == kid && k.State == StatePrePublish {
			target = k
			break
		}
	}
	if target == nil {
		return fmt.Errorf("pre-published key %q not found", kid)
	}
	for _, k := range m.keys {
		if k.State == StateActive {
			k.State = StateVerifyOnly
		}
	}
	target.State = StateActive
	target.ActivatedAt = now
	return nil
}

// RetireVerifyOnly executes Stage 3 of Zero-401 rotation: removes VERIFY_ONLY keys from JWKS.
func (m *Manager) RetireVerifyOnly() int {
	now := m.now()
	if m.store != nil {
		_, _ = m.store.RetireVerifyOnlyKeys(now)
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	retired := 0
	kept := make([]*KeyEntry, 0, len(m.keys))
	for _, k := range m.keys {
		if k.State == StateVerifyOnly {
			k.State = StateRetired
			k.RetiredAt = now
			retired++
			continue
		}
		kept = append(kept, k)
	}
	m.keys = kept
	return retired
}

// StartRotation runs the full 3-stage Zero-401 rotation:
// 1) PrePublish immediately,
// 2) after prePublishWait, Activate new key (old becomes VERIFY_ONLY),
// 3) after retireWait, RetireVerifyOnly removes old keys from JWKS.
func (m *Manager) StartRotation(ctx context.Context, prePublishWait, retireWait time.Duration) (string, error) {
	m.mu.Lock()
	if m.rotating {
		m.mu.Unlock()
		return "", ErrRotationInProgress
	}
	m.rotating = true
	m.mu.Unlock()

	kid, err := m.PrePublish()
	if err != nil {
		m.mu.Lock()
		m.rotating = false
		m.mu.Unlock()
		return "", err
	}

	go func() {
		defer func() {
			m.mu.Lock()
			m.rotating = false
			m.mu.Unlock()
		}()
		if !sleepCtx(ctx, prePublishWait) {
			return
		}
		if err := m.Activate(kid); err != nil {
			return
		}
		if !sleepCtx(ctx, retireWait) {
			return
		}
		m.RetireVerifyOnly()
	}()

	return kid, nil
}

// StartAutoRotate periodically triggers 3-stage Zero-401 rotations until ctx is cancelled.
func (m *Manager) StartAutoRotate(ctx context.Context, interval, prePublishWait, retireWait time.Duration) {
	if interval <= 0 {
		return
	}
	go func() {
		ticker := time.NewTicker(interval)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				_, _ = m.StartRotation(ctx, prePublishWait, retireWait)
			}
		}
	}()
}

func sleepCtx(ctx context.Context, d time.Duration) bool {
	if d <= 0 {
		return ctx.Err() == nil
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-timer.C:
		return true
	}
}
