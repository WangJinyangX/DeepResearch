// SPDX-License-Identifier: MIT
package main

import (
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func testTarget(s *httptest.Server) string { return s.URL + "/healthz" }

func TestActualLocalHTTPStatusesAndCompleteResponse(t *testing.T) {
	for _, status := range []int{200, 204, 201, 301, 404, 503} {
		t.Run(fmt.Sprint(status), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method != http.MethodGet || r.URL.Path != "/healthz" {
					t.Error("incorrect health request")
				}
				w.WriteHeader(status)
				if status != 204 {
					_, _ = w.Write([]byte("synthetic real health body"))
				}
			}))
			defer server.Close()
			err := checkHealth(testTarget(server), time.Second)
			if (err == nil) != (status >= 200 && status < 300) {
				t.Fatalf("status %d: %v", status, err)
			}
		})
	}
}

func TestNoRedirectOrProxy(t *testing.T) {
	var redirected atomic.Int32
	destination := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		redirected.Add(1)
		w.WriteHeader(200)
	}))
	defer destination.Close()
	t.Setenv("HTTP_PROXY", destination.URL)
	t.Setenv("http_proxy", destination.URL)
	redirect := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, testTarget(destination), http.StatusFound)
	}))
	defer redirect.Close()
	if checkHealth(testTarget(redirect), time.Second) == nil || redirected.Load() != 0 {
		t.Fatal("health redirect unexpectedly followed")
	}
	healthy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(200)
	}))
	defer healthy.Close()
	if err := checkHealth(testTarget(healthy), time.Second); err != nil || redirected.Load() != 0 {
		t.Fatalf("fixed loopback health could not use direct HTTP: %v", err)
	}
}

func TestTruncatedAndOversizedBodiesFail(t *testing.T) {
	for _, name := range []string{"truncated", "oversized"} {
		t.Run(name, func(t *testing.T) {
			s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if name == "truncated" {
					w.Header().Set("Content-Length", "100")
					w.WriteHeader(200)
					_, _ = w.Write([]byte("short"))
				} else {
					w.WriteHeader(200)
					_, _ = w.Write([]byte(strings.Repeat("x", maxHealthBody+1)))
				}
			}))
			defer s.Close()
			if checkHealth(testTarget(s), time.Second) == nil {
				t.Fatal("incomplete/oversized body accepted")
			}
		})
	}
}

func TestTimeoutIncludesBothHeadersAndResponseBody(t *testing.T) {
	for _, body := range []bool{false, true} {
		t.Run(fmt.Sprint(body), func(t *testing.T) {
			s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if body {
					w.WriteHeader(200)
					w.(http.Flusher).Flush()
				}
				select {
				case <-r.Context().Done():
				case <-time.After(2 * time.Second):
				}
			}))
			defer s.Close()
			start := time.Now()
			if checkHealth(testTarget(s), 100*time.Millisecond) == nil || time.Since(start) > time.Second {
				t.Fatal("whole request did not obey deadline")
			}
		})
	}
}

func TestRefusedConnectionAndNonLoopbackTargetsFail(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := listener.Addr().String()
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}
	if checkHealth("http://"+addr+"/healthz", time.Second) == nil {
		t.Fatal("closed port accepted")
	}
	for _, endpoint := range []string{"http://example.invalid/healthz", "http://127.0.0.1/readyz",
		"http://localhost/healthz", "http://127.0.0.1/healthz?x=1", "https://127.0.0.1/healthz"} {
		if checkHealth(endpoint, time.Second) == nil {
			t.Fatal("non-contract target accepted")
		}
	}
}
