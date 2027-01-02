package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type roleSpec struct {
	Name             string   `json:"role_name"`
	AllowedAudiences []string `json:"allowed_audiences"`
	AllowedScopes    []string `json:"allowed_scopes"`
	CanSignJWT       bool     `json:"can_sign_jwt"`
	CanRotate        bool     `json:"can_rotate"`
	OutFile          string   `json:"-"`
}

func main() {
	endpoint := flag.String("endpoint", envOrDefault("KMS_ENDPOINT", "http://kms:8443"), "KMS base URL")
	outDir := flag.String("out-dir", envOrDefault("KMS_INIT_OUT_DIR", "/kms-secrets"), "directory (tmpfs) to write per-service AppRole JSON files")
	flag.Parse()

	bootstrapToken := os.Getenv("KMS_BOOTSTRAP_TOKEN")
	if bootstrapToken == "" {
		log.Fatal("KMS_BOOTSTRAP_TOKEN is required")
	}

	if err := os.MkdirAll(*outDir, 0o755); err != nil {
		log.Fatalf("create out-dir: %v", err)
	}

	roles := []roleSpec{
		{
			Name:             "dify-api",
			AllowedAudiences: []string{"app-runtime"},
			AllowedScopes:    []string{"run:execute"},
			CanSignJWT:       true,
			CanRotate:        false,
			OutFile:          filepath.Join(*outDir, "api-approle.json"),
		},
		{
			Name:             "dify-worker",
			AllowedAudiences: []string{"app-runtime"},
			AllowedScopes:    []string{"run:execute"},
			CanSignJWT:       true,
			CanRotate:        false,
			OutFile:          filepath.Join(*outDir, "worker-approle.json"),
		},
	}

	client := &http.Client{Timeout: 10 * time.Second}
	baseURL := strings.TrimRight(*endpoint, "/")

	for _, role := range roles {
		if err := provisionRole(client, baseURL, bootstrapToken, role); err != nil {
			log.Fatalf("provision role %q: %v", role.Name, err)
		}
		log.Printf("provisioned AppRole for %s -> %s", role.Name, role.OutFile)
	}
}

func provisionRole(client *http.Client, baseURL, bootstrapToken string, role roleSpec) error {
	body, err := json.Marshal(role)
	if err != nil {
		return err
	}
	req, err := http.NewRequest(http.MethodPost, baseURL+"/v1/auth/approle/roles", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-KMS-Bootstrap-Token", bootstrapToken)

	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, 16<<10))
	if err != nil {
		return err
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("unexpected status %d: %s", resp.StatusCode, strings.TrimSpace(string(respBytes)))
	}

	// Write atomically so consumers never observe a partial file.
	tmp := role.OutFile + ".tmp"
	if err := os.WriteFile(tmp, respBytes, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, role.OutFile)
}

func envOrDefault(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
