package main

import (
	"encoding/json"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
)

func main() {
	router := chi.NewRouter()
	router.Get("/health", func(w http.ResponseWriter, r *http.Request) {
		write(w, 200, map[string]string{"status": "ok", "service": "scopeatlas-go-api"})
	})
	inference := os.Getenv("INFERENCE_URL")
	if inference == "" {
		inference = "http://localhost:8081"
	}
	target, err := url.Parse(inference)
	if err != nil {
		log.Fatal(err)
	}
	proxy := httputil.NewSingleHostReverseProxy(target)
	proxy.ModifyResponse = func(resp *http.Response) error {
		resp.Header.Set("X-Content-Type-Options", "nosniff")
		resp.Header.Set("Cache-Control", "no-store")
		return nil
	}
	router.Post("/api/v1/classify", func(w http.ResponseWriter, r *http.Request) {
		r.Body = http.MaxBytesReader(w, r.Body, 16*1024)
		proxy.ServeHTTP(w, r)
	})
	router.Get("/api/v1/taxonomy", func(w http.ResponseWriter, r *http.Request) {
		path := os.Getenv("TAXONOMY_PATH")
		if path == "" {
			path = "../../taxonomy/versions/1.0.0.json"
		}
		http.ServeFile(w, r, path)
	})
	addr := os.Getenv("API_ADDR")
	if addr == "" {
		addr = ":8080"
	}
	srv := &http.Server{Addr: addr, Handler: secureHeaders(router), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 60 * time.Second}
	log.Printf("ScopeAtlas Go API listening on %s", addr)
	log.Fatal(srv.ListenAndServe())
}
func write(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
func secureHeaders(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		allowed := strings.Split(os.Getenv("CORS_ORIGINS"), ",")
		if origin != "" {
			for _, v := range allowed {
				if origin == strings.TrimSpace(v) {
					w.Header().Set("Access-Control-Allow-Origin", origin)
				}
			}
		}
		w.Header().Set("Vary", "Origin")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		next.ServeHTTP(w, r)
	})
}
