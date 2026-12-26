// SPDX-License-Identifier: MIT
// The Web health command checks the real local Nginx-to-Backend health endpoint.
package main

import (
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"time"
)

const (
	healthURL = "http://127.0.0.1/healthz"
	// Keep the existing 5s Docker hard deadline; the performance profile still has its 3s outer deadline.
	healthBudget  = 5 * time.Second
	maxHealthBody = 1 << 20
)

func checkHealth(target string, budget time.Duration) error {
	// Production takes no URL argument. The fixed loopback constraint also applies to the test helper.
	u, err := url.Parse(target)
	if err != nil || u.Scheme != "http" || u.Hostname() != "127.0.0.1" || u.User != nil ||
		u.Path != "/healthz" || u.RawPath != "" || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" {
		return errors.New("invalid local health endpoint")
	}
	tx := &http.Transport{
		Proxy:                  nil,
		DialContext:            (&net.Dialer{Timeout: budget}).DialContext,
		DisableKeepAlives:      true,
		DisableCompression:     true,
		MaxResponseHeaderBytes: 64 << 10,
	}
	defer tx.CloseIdleConnections()
	client := &http.Client{
		Transport:     tx,
		Timeout:       budget,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	req, err := http.NewRequest(http.MethodGet, target, nil)
	if err != nil {
		return err
	}
	req.Close = true
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("health HTTP status %d", resp.StatusCode)
	}
	n, err := io.Copy(io.Discard, io.LimitReader(resp.Body, maxHealthBody+1))
	if err != nil {
		return err
	}
	if n > maxHealthBody {
		return errors.New("oversized health response")
	}
	return nil
}

func main() {
	if len(os.Args) != 1 || checkHealth(healthURL, healthBudget) != nil {
		os.Exit(1)
	}
}
