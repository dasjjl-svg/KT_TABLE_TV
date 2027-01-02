// SPDX-License-Identifier: MIT
package hausb

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

const gzipLayer = "application/vnd.oci.image.layer.v1.tar+gzip"

func digestOf(b []byte) string {
	sum := sha256.Sum256(b)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// fakeRegistry answers like ghcr.io: anonymous token, index, manifest, and blobs that are served from
// another host after a redirect.
type fakeRegistry struct {
	t     *testing.T
	main  *httptest.Server
	files *httptest.Server

	mu        sync.Mutex
	documents map[string][]byte // tag or digest -> JSON
	blobs     map[string][]byte
	log       []string
	tokens    int // tokens given out; only the newest is good

	// fault may take over the answer to a blob request.
	fault func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool
}

func newFake(t *testing.T) *fakeRegistry {
	f := &fakeRegistry{t: t, documents: map[string][]byte{}, blobs: map[string][]byte{}}
	f.main = httptest.NewTLSServer(http.HandlerFunc(f.serve))
	f.files = httptest.NewTLSServer(http.HandlerFunc(f.serveFile))
	t.Cleanup(f.main.Close)
	t.Cleanup(f.files.Close)
	return f
}

func (f *fakeRegistry) client() *http.Client {
	c := f.main.Client()
	pool := c.Transport.(*http.Transport).TLSClientConfig.RootCAs
	pool.AddCert(f.files.Certificate())
	return c
}

func (f *fakeRegistry) options(stick, cache string) Options {
	return Options{Stick: stick, Cache: cache, Registry: f.main.URL, HTTP: f.client(),
		Now: func() time.Time { return time.Unix(1767312000, 0) }}
}

func (f *fakeRegistry) serve(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.log = append(f.log, r.URL.Path)
	if strings.Contains(r.UserAgent(), "Go-http") || r.UserAgent() == "" {
		f.t.Errorf("user agent %q", r.UserAgent())
	}
	if r.URL.Path == "/token" {
		if q := r.URL.Query(); q.Get("service") != "ghcr.io" || q.Get("scope") != "repository:home-assistant/home-assistant:pull" {
			f.t.Errorf("token query %v", q)
		}
		f.tokens++
		fmt.Fprintf(w, `{"token":"t%d"}`, f.tokens)
		return
	}
	if r.Header.Get("Authorization") != fmt.Sprintf("Bearer t%d", f.tokens) || f.tokens == 0 {
		w.Header().Set("WWW-Authenticate", `Bearer realm="`+f.main.URL+`/token",service="ghcr.io",scope="ignored"`)
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	const root = "/v2/home-assistant/home-assistant/"
	if ref, ok := strings.CutPrefix(r.URL.Path, root+"manifests/"); ok && f.documents[ref] != nil {
		if !strings.Contains(r.Header.Get("Accept"), "image.index.v1+json") {
			f.t.Errorf("accept %q", r.Header.Get("Accept"))
		}
		w.Write(f.documents[ref])
		return
	}
	if digest, ok := strings.CutPrefix(r.URL.Path, root+"blobs/"); ok && f.blobs[digest] != nil {
		http.Redirect(w, r, f.files.URL+"/"+digest+"?signature=x", http.StatusTemporaryRedirect)
		return
	}
	http.NotFound(w, r)
}

func (f *fakeRegistry) serveFile(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	digest := strings.TrimPrefix(r.URL.Path, "/")
	blob, fault := f.blobs[digest], f.fault
	f.log = append(f.log, "file "+r.Header.Get("Range"))
	f.mu.Unlock()
	if r.Header.Get("Authorization") != "" {
		f.t.Error("the token went to another host")
	}
	if fault != nil && fault(w, r, digest, blob) {
		return
	}
	http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(blob))
}

type entry struct {
	name string
	kind byte
	data string // contents, or the target of a link
	mode int64
	uid  int
	gid  int
}

func file(name, data string) entry {
	return entry{name: name, kind: tar.TypeReg, data: data, mode: 0o644}
}
func dir(name string) entry      { return entry{name: name, kind: tar.TypeDir, mode: 0o755} }
func link(name, to string) entry { return entry{name: name, kind: tar.TypeLink, data: to} }
func symlink(name, to string) entry {
	return entry{name: name, kind: tar.TypeSymlink, data: to, mode: 0o777}
}

func tarOf(t testing.TB, entries ...entry) []byte {
	var b bytes.Buffer
	w := tar.NewWriter(&b)
	for i, e := range entries {
		h := &tar.Header{Name: e.name, Typeflag: e.kind, Mode: e.mode, Uid: e.uid, Gid: e.gid, ModTime: time.Unix(1700000000+int64(i), 0)}
		switch e.kind {
		case tar.TypeReg:
			h.Size = int64(len(e.data))
		case tar.TypeLink, tar.TypeSymlink:
			h.Linkname = e.data
		case tar.TypeChar:
			h.Devmajor, h.Devminor = 1, 3
		}
		if err := w.WriteHeader(h); err != nil {
			t.Fatal(err)
		}
		if h.Size > 0 {
			io.WriteString(w, e.data)
		}
	}
	w.Close()
	return b.Bytes()
}

func gz(b []byte) []byte {
	var out bytes.Buffer
	w, _ := gzip.NewWriterLevel(&out, gzip.BestSpeed)
	w.Write(b)
	w.Close()
	return out.Bytes()
}

type layer struct {
	mediaType   string
	plain, pack []byte
}

// publish puts an image on the registry under the tag "stable" and returns its index digest.
func (f *fakeRegistry) publish(version string, layers ...[]byte) string {
	var ls []layer
	for _, l := range layers {
		ls = append(ls, layer{gzipLayer, l, gz(l)})
	}
	return f.publishLayers(version, ls...)
}

func (f *fakeRegistry) publishLayers(version string, layers ...layer) string {
	f.mu.Lock()
	defer f.mu.Unlock()
	add := func(b []byte) map[string]any {
		f.blobs[digestOf(b)] = b
		return map[string]any{"digest": digestOf(b), "size": len(b)}
	}
	var descriptors []map[string]any
	var diffs []string
	for _, l := range layers {
		d := add(l.pack)
		d["mediaType"] = l.mediaType
		descriptors = append(descriptors, d)
		diffs = append(diffs, digestOf(l.plain))
	}
	config, _ := json.Marshal(map[string]any{"architecture": "arm64", "os": "linux", "created": "2026-12-20T10:00:00Z",
		"config": map[string]any{"Env": []string{"PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "UV_SYSTEM_PYTHON=true", "BAD=a\nb"},
			"Labels": map[string]string{"io.hass.version": version}},
		"rootfs": map[string]any{"type": "layers", "diff_ids": diffs}})
	c := add(config)
	c["mediaType"] = "application/vnd.oci.image.config.v1+json"
	manifest, _ := json.Marshal(map[string]any{"schemaVersion": 2, "config": c, "layers": descriptors})
	index, _ := json.Marshal(map[string]any{"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": []any{
		map[string]any{"digest": "sha256:" + strings.Repeat("0", 64), "size": 1, "platform": map[string]string{"architecture": "amd64", "os": "linux"}},
		map[string]any{"digest": "sha256:" + strings.Repeat("1", 64), "size": 1, "platform": map[string]string{"architecture": "unknown", "os": "unknown"}},
		map[string]any{"digest": digestOf(manifest), "size": len(manifest), "platform": map[string]string{"architecture": "arm64", "os": "linux"}}}})
	f.documents["stable"] = index
	f.documents[digestOf(index)] = index
	f.documents[digestOf(manifest)] = manifest
	return digestOf(index)
}
