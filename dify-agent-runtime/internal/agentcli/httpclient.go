package agentcli

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"mime"
	"mime/multipart"
	"net"
	"net/http"
	"net/textproto"
	"os"
	"strings"
	"time"
)

// HTTPClient wraps HTTP interactions with the Agent Stub server.
type HTTPClient struct {
	baseURL         string
	client          *http.Client
	openUploadFile  func(string) (io.ReadCloser, error)
	doUploadRequest func(*http.Request) (*http.Response, error)
}

var errUploadRequestAborted = errors.New("upload request aborted")

const (
	agentStubAuthorizationExpiredCode = "agent_stub_authorization_expired"
	tunnelUnavailableCode             = "tunnel_unavailable"
	tunnelClosedCode                  = "tunnel_closed"
	tunnelDisconnectedCode            = "tunnel_disconnected"
	headerTunnelToken                 = "X-Dify-Tunnel-Token"
	defaultUploadRequestTimeout       = 180 * time.Second
)

type agentStubHTTPError struct {
	statusCode int
	code       string
	message    string
}

func (e *agentStubHTTPError) Error() string {
	switch e.code {
	case agentStubAuthorizationExpiredCode:
		return fmt.Sprintf(
			"HTTP %d: Agent Stub authorization expired after 5 minutes; the authorization in this process will not refresh automatically; start a new shell tool call and retry the command",
			e.statusCode,
		)
	case tunnelClosedCode:
		return fmt.Sprintf("HTTP %d: Agent Stub tunnel is closed (%s)", e.statusCode, e.message)
	case tunnelUnavailableCode:
		return fmt.Sprintf("HTTP %d: Agent Stub tunnel is unavailable (%s)", e.statusCode, e.message)
	case tunnelDisconnectedCode:
		return fmt.Sprintf("HTTP %d: Agent Stub tunnel disconnected while processing the request (%s)", e.statusCode, e.message)
	default:
		return fmt.Sprintf("HTTP %d: %s", e.statusCode, e.message)
	}
}

type controlPlaneRoundTripper struct {
	base      http.RoundTripper
	authJWE   string
	tokenFile string
}

func (rt *controlPlaneRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	outReq := req.Clone(req.Context())
	if rt.tokenFile != "" {
		rawToken, err := os.ReadFile(rt.tokenFile)
		if err != nil {
			return nil, fmt.Errorf("read tunnel token: %w", err)
		}
		token := strings.TrimSpace(string(rawToken))
		if token == "" {
			return nil, errors.New("tunnel token file is empty")
		}
		outReq.Header.Del("Authorization")
		outReq.Header.Set(headerTunnelToken, token)
	} else if rt.authJWE != "" {
		outReq.Header.Set("Authorization", "Bearer "+rt.authJWE)
	}
	return rt.base.RoundTrip(outReq)
}

func newControlPlaneHTTPClient(
	env *Environment,
	endpoint *Endpoint,
	timeout time.Duration,
	checkRedirect func(*http.Request, []*http.Request) error,
) *http.Client {
	base := http.DefaultTransport
	tokenFile := ""
	if endpoint != nil && endpoint.SocketPath != "" {
		socketPath := endpoint.SocketPath
		dialer := &net.Dialer{Timeout: 10 * time.Second}
		base = &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				return dialer.DialContext(ctx, "unix", socketPath)
			},
			// Prevent HTTP_PROXY/HTTPS_PROXY from hijacking local UDS proxy traffic.
			Proxy: nil,
		}
		tokenFile = endpoint.TokenFile
	}

	authJWE := ""
	if env != nil {
		authJWE = env.AuthJWE
	}

	return &http.Client{
		Timeout:       timeout,
		CheckRedirect: checkRedirect,
		Transport: &controlPlaneRoundTripper{
			base:      base,
			authJWE:   authJWE,
			tokenFile: tokenFile,
		},
	}
}

// NewHTTPClient creates a new HTTP client for the Agent Stub API.
func NewHTTPClient(env *Environment) *HTTPClient {
	return NewHTTPClientWithTimeout(env, 30*time.Second)
}

// NewHTTPClientWithTimeout creates a client with a custom timeout.
func NewHTTPClientWithTimeout(env *Environment, timeout time.Duration) *HTTPClient {
	var endpoint *Endpoint
	baseURL := ""
	if env != nil {
		baseURL = env.URL
		if resolved, err := env.resolveEndpoint(); err == nil {
			endpoint = resolved
			baseURL = resolved.URL
		}
	}
	return &HTTPClient{
		baseURL:         baseURL,
		client:          newControlPlaneHTTPClient(env, endpoint, timeout, nil),
		openUploadFile:  openUploadSource,
		doUploadRequest: doUploadRequest,
	}
}

func openUploadSource(path string) (io.ReadCloser, error) {
	return os.Open(path)
}

func doUploadRequest(req *http.Request) (*http.Response, error) {
	return (&http.Client{Timeout: defaultUploadRequestTimeout}).Do(req)
}

// postJSON sends a POST request with JSON body and returns the response body.
func (c *HTTPClient) postJSON(path string, payload any) ([]byte, int, error) {
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, 0, fmt.Errorf("marshal request: %w", err)
	}

	req, err := http.NewRequest("POST", c.baseURL+path, bytes.NewReader(body))
	if err != nil {
		return nil, 0, fmt.Errorf("create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("read response: %w", err)
	}
	return respBody, resp.StatusCode, nil
}

// getJSON sends a GET request and returns the response body.
func (c *HTTPClient) getJSON(path string, params map[string]string) ([]byte, int, error) {
	req, err := http.NewRequest("GET", c.baseURL+path, nil)
	if err != nil {
		return nil, 0, fmt.Errorf("create request: %w", err)
	}

	if len(params) > 0 {
		q := req.URL.Query()
		for k, v := range params {
			q.Set(k, v)
		}
		req.URL.RawQuery = q.Encode()
	}

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("read response: %w", err)
	}
	return respBody, resp.StatusCode, nil
}

// patchJSON sends a PATCH request with JSON body.
func (c *HTTPClient) patchJSON(path string, payload any) ([]byte, int, error) {
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, 0, fmt.Errorf("marshal request: %w", err)
	}

	req, err := http.NewRequest("PATCH", c.baseURL+path, bytes.NewReader(body))
	if err != nil {
		return nil, 0, fmt.Errorf("create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("read response: %w", err)
	}
	return respBody, resp.StatusCode, nil
}

// putJSON sends a PUT request with JSON body.
func (c *HTTPClient) putJSON(path string, payload any) ([]byte, int, error) {
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, 0, fmt.Errorf("marshal request: %w", err)
	}

	req, err := http.NewRequest("PUT", c.baseURL+path, bytes.NewReader(body))
	if err != nil {
		return nil, 0, fmt.Errorf("create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("read response: %w", err)
	}
	return respBody, resp.StatusCode, nil
}

// uploadFile uploads a file to a signed URL using multipart form.
func (c *HTTPClient) uploadFile(uploadURL string, filePath string, filename string, mimetype string) ([]byte, error) {
	file, err := c.openUploadFile(filePath)
	if err != nil {
		return nil, fmt.Errorf("open file: %w", err)
	}
	pipeReader, pipeWriter := io.Pipe()

	req, err := http.NewRequest("POST", uploadURL, pipeReader)
	if err != nil {
		_ = pipeReader.Close()
		_ = pipeWriter.Close()
		_ = file.Close()
		return nil, errors.New("create upload request: invalid signed upload URL")
	}
	multipartWriter := multipart.NewWriter(pipeWriter)
	req.Header.Set("Content-Type", multipartWriter.FormDataContentType())

	writerDone := make(chan error, 1)
	go func() {
		writeErr := writeMultipartFile(multipartWriter, file, filename, mimetype)
		if closeErr := file.Close(); writeErr == nil && closeErr != nil {
			writeErr = fmt.Errorf("close file: %w", closeErr)
		}
		if writeErr != nil {
			_ = pipeWriter.CloseWithError(writeErr)
		} else {
			writeErr = pipeWriter.Close()
		}
		writerDone <- writeErr
	}()

	resp, requestErr := c.doUploadRequest(req)
	_ = pipeReader.CloseWithError(errUploadRequestAborted)

	const maxUploadResponseBytes = 1024 * 1024
	var respBody []byte
	var responseErr error
	if resp != nil {
		defer func() { _ = resp.Body.Close() }()
		respBody, responseErr = io.ReadAll(io.LimitReader(resp.Body, maxUploadResponseBytes+1))
	}

	writerErr := <-writerDone
	if resp != nil && (resp.StatusCode < http.StatusOK || resp.StatusCode >= http.StatusMultipleChoices) {
		if len(respBody) > maxUploadResponseBytes {
			respBody = respBody[:maxUploadResponseBytes]
		}
		return nil, fmt.Errorf("upload failed with status %d: %s", resp.StatusCode, string(respBody))
	}
	if requestErr != nil {
		if writerErr != nil && !isUploadWriterAbort(writerErr) {
			return nil, writerErr
		}
		if errors.Is(requestErr, context.DeadlineExceeded) || os.IsTimeout(requestErr) {
			return nil, errors.New("upload request timed out")
		}
		return nil, errors.New("upload request failed")
	}
	if writerErr != nil && !isUploadWriterAbort(writerErr) {
		return nil, writerErr
	}
	if isUploadWriterAbort(writerErr) {
		return nil, errors.New("upload request completed before multipart body was fully written")
	}
	if responseErr != nil {
		return nil, fmt.Errorf("read upload response: %w", responseErr)
	}
	if len(respBody) > maxUploadResponseBytes {
		return nil, fmt.Errorf("upload response exceeds %d bytes", maxUploadResponseBytes)
	}
	return respBody, nil
}

func isUploadWriterAbort(err error) bool {
	return errors.Is(err, errUploadRequestAborted) || errors.Is(err, io.ErrClosedPipe)
}

func writeMultipartFile(
	writer *multipart.Writer,
	file io.Reader,
	filename string,
	mimetype string,
) (resultErr error) {
	defer func() {
		if closeErr := writer.Close(); resultErr == nil && closeErr != nil {
			resultErr = fmt.Errorf("close multipart writer: %w", closeErr)
		}
	}()

	h := make(textproto.MIMEHeader)
	h.Set("Content-Disposition", fmt.Sprintf(`form-data; name="file"; filename="%s"`, filename))
	h.Set("Content-Type", mimetype)
	part, err := writer.CreatePart(h)
	if err != nil {
		return fmt.Errorf("create form file: %w", err)
	}
	if _, err := io.Copy(part, file); err != nil {
		return fmt.Errorf("copy file content: %w", err)
	}
	return nil
}

// downloadFromURL fetches bytes before any destination is changed. Managed
// configuration files are served directly by the signed file service. A
// redirect can be an interactive login, not the authorized file.
func (c *HTTPClient) downloadFromURL(downloadURL string, config *FileDownloadResponse) ([]byte, error) {
	dlClient := &http.Client{Timeout: 120 * time.Second}
	if config != nil {
		dlClient.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	}
	resp, err := dlClient.Get(downloadURL)
	if err != nil {
		// Transport errors can include the signed address.
		return nil, errors.New("file download request failed")
	}
	defer func() { _ = resp.Body.Close() }()
	if config != nil {
		return readConfigFile(resp, config)
	}

	if resp.StatusCode >= 400 {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("download failed with status %d: %s", resp.StatusCode, string(body))
	}
	return io.ReadAll(resp.Body)
}

// readConfigFile accepts only a complete response matching the trusted
// download metadata. Never put a signed URL or a server error page in output.
func readConfigFile(resp *http.Response, config *FileDownloadResponse) ([]byte, error) {
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("config file download failed with status %d; check file service access", resp.StatusCode)
	}
	if config.Size < 0 || config.Size == math.MaxInt64 {
		return nil, errors.New("invalid config file size")
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, config.Size+1))
	if err != nil {
		return nil, errors.New("could not read config file data")
	}
	if int64(len(data)) != config.Size {
		return nil, errors.New("config file size mismatch; check file service access")
	}
	expected, _, _ := mime.ParseMediaType(config.MimeType)
	if expected == "" || expected == "application/octet-stream" {
		expected = guessMIMEType(config.Filename)
	}
	detected, _, _ := mime.ParseMediaType(http.DetectContentType(data))
	if detected == "text/html" && expected != "text/html" {
		return nil, errors.New("unexpected HTML instead of config file; check file service access")
	}
	switch expected {
	case "image/png", "image/jpeg", "image/gif", "image/webp":
		if detected != expected {
			return nil, errors.New("config image content does not match its media type")
		}
	}
	return data, nil
}

// checkHTTPError returns a formatted error if status >= 400.
func checkHTTPError(body []byte, statusCode int, operation string) error {
	if statusCode < 400 {
		return nil
	}
	var detail struct {
		Detail any `json:"detail"`
	}
	if json.Unmarshal(body, &detail) == nil && detail.Detail != nil {
		return fmt.Errorf("agent stub %s failed (HTTP %d): %v", operation, statusCode, detail.Detail)
	}
	return fmt.Errorf("agent stub %s failed (HTTP %d): %s", operation, statusCode, string(body))
}

// checkAgentStubHTTPError decodes structured errors for Agent-visible
// connect, file, and config commands. Drive retains its legacy error contract.
func checkAgentStubHTTPError(body []byte, statusCode int) error {
	if statusCode < 400 {
		return nil
	}

	message := string(body)
	code := ""
	var response struct {
		Detail json.RawMessage `json:"detail"`
	}
	if json.Unmarshal(body, &response) == nil && len(response.Detail) > 0 {
		var detailMessage string
		if json.Unmarshal(response.Detail, &detailMessage) == nil {
			message = detailMessage
		} else {
			var detail struct {
				Code    string `json:"code"`
				Message string `json:"message"`
			}
			if json.Unmarshal(response.Detail, &detail) == nil {
				code = detail.Code
				if detail.Message != "" {
					message = detail.Message
				} else {
					message = string(response.Detail)
				}
			}
		}
	}
	return &agentStubHTTPError{statusCode: statusCode, code: code, message: message}
}
