package auth

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

const (
	defaultK8sTokenPath = "/var/run/secrets/kubernetes.io/serviceaccount/token"
	defaultK8sCAPath    = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
	defaultK8sAudience  = "dify-kms"
)

// K8sReviewerConfig configures the Kubernetes authentication.k8s.io/v1 TokenReview client.
type K8sReviewerConfig struct {
	APIServerURL     string
	ReviewerJWTPath  string
	ReviewerJWT      string
	CACertPath       string
	ExpectedAudience string
	HTTPClient       *http.Client
}

// K8sAPITokenReviewer validates Projected ServiceAccount Tokens via the K8s TokenReview API.
type K8sAPITokenReviewer struct {
	apiURL          string
	reviewerJWTPath string
	reviewerJWT     string
	audience        string
	client          *http.Client
}

// NewK8sAPITokenReviewer constructs a TokenReviewer backed by the Kubernetes API server.
func NewK8sAPITokenReviewer(cfg K8sReviewerConfig) (*K8sAPITokenReviewer, error) {
	apiURL := strings.TrimRight(strings.TrimSpace(cfg.APIServerURL), "/")
	if apiURL == "" {
		host := os.Getenv("KUBERNETES_SERVICE_HOST")
		port := os.Getenv("KUBERNETES_SERVICE_PORT")
		if host == "" || port == "" {
			return nil, errors.New("kubernetes API server URL is not configured")
		}
		if strings.Contains(host, ":") && !strings.HasPrefix(host, "[") {
			host = "[" + host + "]"
		}
		apiURL = "https://" + host + ":" + port
	}

	aud := strings.TrimSpace(cfg.ExpectedAudience)
	if aud == "" {
		aud = defaultK8sAudience
	}

	tokenPath := strings.TrimSpace(cfg.ReviewerJWTPath)
	if tokenPath == "" && strings.TrimSpace(cfg.ReviewerJWT) == "" {
		tokenPath = defaultK8sTokenPath
	}

	client := cfg.HTTPClient
	if client == nil {
		tlsCfg := &tls.Config{MinVersion: tls.VersionTLS12}
		caPath := strings.TrimSpace(cfg.CACertPath)
		if caPath == "" {
			if _, err := os.Stat(defaultK8sCAPath); err == nil {
				caPath = defaultK8sCAPath
			}
		}
		if caPath != "" {
			caPEM, err := os.ReadFile(caPath)
			if err != nil {
				return nil, fmt.Errorf("read k8s CA cert %q: %w", caPath, err)
			}
			pool := x509.NewCertPool()
			if !pool.AppendCertsFromPEM(caPEM) {
				return nil, fmt.Errorf("invalid k8s CA cert %q", caPath)
			}
			tlsCfg.RootCAs = pool
		}
		client = &http.Client{
			Timeout:   5 * time.Second,
			Transport: &http.Transport{TLSClientConfig: tlsCfg},
		}
	}

	return &K8sAPITokenReviewer{
		apiURL:          apiURL,
		reviewerJWTPath: tokenPath,
		reviewerJWT:     strings.TrimSpace(cfg.ReviewerJWT),
		audience:        aud,
		client:          client,
	}, nil
}

func (r *K8sAPITokenReviewer) loadReviewerJWT() (string, error) {
	if r.reviewerJWT != "" {
		return r.reviewerJWT, nil
	}
	raw, err := os.ReadFile(r.reviewerJWTPath)
	if err != nil {
		return "", fmt.Errorf("read reviewer serviceaccount token: %w", err)
	}
	token := strings.TrimSpace(string(raw))
	if token == "" {
		return "", errors.New("reviewer serviceaccount token is empty")
	}
	return token, nil
}

type tokenReviewRequest struct {
	APIVersion string `json:"apiVersion"`
	Kind       string `json:"kind"`
	Spec       struct {
		Token     string   `json:"token"`
		Audiences []string `json:"audiences,omitempty"`
	} `json:"spec"`
}

type tokenReviewResponse struct {
	Status struct {
		Authenticated bool `json:"authenticated"`
		User          struct {
			Username string `json:"username"`
		} `json:"user"`
		Audiences []string `json:"audiences"`
		Error     string   `json:"error"`
	} `json:"status"`
}

// Review calls POST /apis/authentication.k8s.io/v1/tokenreviews and extracts (namespace, serviceaccount).
func (r *K8sAPITokenReviewer) Review(ctx context.Context, saToken string) (K8sIdentity, error) {
	reviewerToken, err := r.loadReviewerJWT()
	if err != nil {
		return K8sIdentity{}, err
	}

	var payload tokenReviewRequest
	payload.APIVersion = "authentication.k8s.io/v1"
	payload.Kind = "TokenReview"
	payload.Spec.Token = saToken
	if r.audience != "" {
		payload.Spec.Audiences = []string{r.audience}
	}
	body, err := json.Marshal(payload)
	if err != nil {
		return K8sIdentity{}, err
	}

	req, err := http.NewRequestWithContext(
		ctx,
		http.MethodPost,
		r.apiURL+"/apis/authentication.k8s.io/v1/tokenreviews",
		bytes.NewReader(body),
	)
	if err != nil {
		return K8sIdentity{}, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+reviewerToken)

	resp, err := r.client.Do(req)
	if err != nil {
		return K8sIdentity{}, fmt.Errorf("k8s tokenreview request failed: %w", err)
	}
	defer resp.Body.Close()

	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, 64<<10))
	if err != nil {
		return K8sIdentity{}, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return K8sIdentity{}, fmt.Errorf("k8s tokenreview returned status %d", resp.StatusCode)
	}

	var parsed tokenReviewResponse
	if err := json.Unmarshal(respBytes, &parsed); err != nil {
		return K8sIdentity{}, fmt.Errorf("decode tokenreview response: %w", err)
	}
	if !parsed.Status.Authenticated {
		return K8sIdentity{}, ErrInvalidCredentials
	}

	ns, sa, err := parseServiceAccountUsername(parsed.Status.User.Username)
	if err != nil {
		return K8sIdentity{}, err
	}
	return K8sIdentity{Namespace: ns, ServiceAccount: sa}, nil
}

// parseServiceAccountUsername parses "system:serviceaccount:<namespace>:<name>".
func parseServiceAccountUsername(username string) (string, string, error) {
	const prefix = "system:serviceaccount:"
	if !strings.HasPrefix(username, prefix) {
		return "", "", fmt.Errorf("unexpected kubernetes principal %q", username)
	}
	rest := strings.TrimPrefix(username, prefix)
	ns, sa, ok := strings.Cut(rest, ":")
	if !ok || ns == "" || sa == "" || strings.Contains(sa, ":") {
		return "", "", fmt.Errorf("malformed serviceaccount username %q", username)
	}
	return ns, sa, nil
}
