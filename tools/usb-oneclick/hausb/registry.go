// SPDX-License-Identifier: MIT
package hausb

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const (
	defaultRegistry = "https://ghcr.io"
	repository      = "home-assistant/home-assistant"
	userAgent       = "oci-pull/1"

	maxDocument = 4 << 20 // manifest, index and image configuration
	maxLayers   = 127     // the same limit as container tools
	maxDownload = 3 << 30 // all layers together, compressed
	attempts    = 5       // per request
	stall       = 60 * time.Second
)

var digestForm = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
var tagForm = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$`)

type descriptor struct {
	MediaType   string            `json:"mediaType"`
	Digest      string            `json:"digest"`
	Size        int64             `json:"size"`
	Annotations map[string]string `json:"annotations"`
	Platform    *struct {
		Architecture string `json:"architecture"`
		OS           string `json:"os"`
	} `json:"platform"`
}

// An index and a manifest in one: only one of Manifests and Layers is set.
type document struct {
	SchemaVersion int          `json:"schemaVersion"`
	MediaType     string       `json:"mediaType"`
	Manifests     []descriptor `json:"manifests"`
	Config        descriptor   `json:"config"`
	Layers        []descriptor `json:"layers"`
}

type imageConfig struct {
	Architecture string    `json:"architecture"`
	OS           string    `json:"os"`
	Created      time.Time `json:"created"`
	Config       struct {
		Env    []string          `json:"Env"`
		Labels map[string]string `json:"Labels"`
	} `json:"config"`
	RootFS struct {
		DiffIDs []string `json:"diff_ids"`
	} `json:"rootfs"`
}

// Release is one published version, as the registry describes it.
type Release struct {
	Version  string    // Home Assistant version, for example 2026.12.4
	Image    string    // digest of the linux/arm64 manifest; identifies the contents
	Index    string    // digest the tag pointed to; equals Image when there is no index
	Created  time.Time // when the image was made
	Download int64     // bytes of all layers, compressed

	layers []descriptor
	config imageConfig
}

// errStatus is an answer that will not change by asking again.
type errStatus struct{ what, status string }

func (e errStatus) Error() string { return e.what + " · 서버 응답 " + e.status }

type registry struct {
	base   *url.URL
	client *http.Client
	token  string
	pause  time.Duration // before the second attempt; doubles each time
}

func newRegistry(base string, client *http.Client) (*registry, error) {
	if base == "" {
		base = defaultRegistry
	}
	u, err := url.Parse(base)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil {
		return nil, errors.New("저장소 주소는 https여야 합니다")
	}
	c := http.Client{}
	if client != nil {
		c = *client
	} else {
		t := http.DefaultTransport.(*http.Transport).Clone()
		t.ResponseHeaderTimeout = stall
		c.Transport = t
	}
	// The registry sends blob requests on to a file server with a signed address, which has no business
	// with the token. net/http would keep it for another port or a subdomain.
	c.CheckRedirect = func(r *http.Request, via []*http.Request) error {
		if r.URL.Scheme != "https" || len(via) > 5 {
			return errors.New("다운로드 주소 오류")
		}
		if r.URL.Host != via[0].URL.Host {
			r.Header.Del("Authorization")
		}
		return nil
	}
	return &registry{base: u, client: &c, pause: time.Second}, nil
}

// login gets the anonymous pull token the registry asks for.
func (r *registry) login(ctx context.Context, challenge string) error {
	kind, rest, _ := strings.Cut(challenge, " ")
	if !strings.EqualFold(kind, "Bearer") {
		return errors.New("저장소가 알 수 없는 인증을 요구합니다")
	}
	field := map[string]string{}
	for _, m := range regexp.MustCompile(`([a-z]+)="([^"]*)"`).FindAllStringSubmatch(rest, -1) {
		field[m[1]] = m[2]
	}
	u, err := url.Parse(field["realm"])
	if err != nil || u.Scheme != "https" || u.Host != r.base.Host {
		return errors.New("저장소의 인증 주소가 올바르지 않습니다")
	}
	q := u.Query()
	q.Set("service", field["service"])
	q.Set("scope", "repository:"+repository+":pull")
	u.RawQuery = q.Encode()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return err
	}
	req.Header.Set("User-Agent", userAgent)
	resp, err := r.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return errStatus{"익명 접속", resp.Status}
	}
	var t struct {
		Token       string `json:"token"`
		AccessToken string `json:"access_token"`
	}
	if err = json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&t); err != nil {
		return err
	}
	if r.token = t.Token; r.token == "" {
		r.token = t.AccessToken
	}
	if r.token == "" {
		return errors.New("저장소가 익명 토큰을 주지 않았습니다")
	}
	return nil
}

// open starts one GET. from asks for the rest of a blob; the caller looks at the status.
func (r *registry) open(ctx context.Context, path, accept string, from int64) (*http.Response, error) {
	for login := false; ; login = true {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, r.base.JoinPath("v2", repository, path).String(), nil)
		if err != nil {
			return nil, err
		}
		req.Header.Set("User-Agent", userAgent)
		// Without this net/http unpacks a gzip answer on its own and the digest no longer fits.
		req.Header.Set("Accept-Encoding", "identity")
		if accept != "" {
			req.Header.Set("Accept", accept)
		}
		if r.token != "" {
			req.Header.Set("Authorization", "Bearer "+r.token)
		}
		if from > 0 {
			req.Header.Set("Range", "bytes="+strconv.FormatInt(from, 10)+"-")
		}
		resp, err := r.client.Do(req)
		if err != nil {
			return nil, err
		}
		if resp.StatusCode != http.StatusUnauthorized || login {
			return resp, nil
		}
		challenge := resp.Header.Get("WWW-Authenticate")
		resp.Body.Close()
		r.token = "" // also when an earlier token ran out
		if err = r.login(ctx, challenge); err != nil {
			return nil, err
		}
	}
}

// retry repeats f while it fails for a reason that may pass.
func (r *registry) retry(ctx context.Context, f func() error) error {
	pause := r.pause
	for n := 1; ; n++ {
		err := f()
		var status errStatus
		if err == nil || ctx.Err() != nil || n == attempts || errors.As(err, &status) {
			return errors.Join(ctx.Err(), err)
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(pause):
			pause *= 2
		}
	}
}

func checkStatus(what string, resp *http.Response) error {
	switch {
	case resp.StatusCode == http.StatusOK || resp.StatusCode == http.StatusPartialContent:
		return nil
	case resp.StatusCode == http.StatusTooManyRequests || resp.StatusCode >= 500:
		return fmt.Errorf("%s · 서버 응답 %s", what, resp.Status)
	}
	return errStatus{what, resp.Status}
}

// document gets a small JSON file and its digest. want is the expected digest or empty.
func (r *registry) document(ctx context.Context, path, accept, want string) (data []byte, digest string, err error) {
	err = r.retry(ctx, func() error {
		ctx, cancel := context.WithTimeout(ctx, stall)
		defer cancel()
		resp, e := r.open(ctx, path, accept, 0)
		if e != nil {
			return e
		}
		defer resp.Body.Close()
		if e = checkStatus("이미지 정보", resp); e != nil {
			return e
		}
		if data, e = io.ReadAll(io.LimitReader(resp.Body, maxDocument+1)); e != nil {
			return e
		}
		if len(data) > maxDocument {
			return errStatus{"이미지 정보", "너무 큽니다"}
		}
		sum := sha256.Sum256(data)
		if digest = "sha256:" + hex.EncodeToString(sum[:]); want != "" && digest != want {
			return errors.New("이미지 정보의 SHA-256이 다릅니다")
		}
		return nil
	})
	return data, digest, err
}

const acceptManifests = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, " +
	"application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"

func (d descriptor) check() error {
	if !digestForm.MatchString(d.Digest) || d.Size <= 0 {
		return errors.New("이미지 목록의 형식이 올바르지 않습니다")
	}
	return nil
}

// resolve finds the linux/arm64 image behind a tag, or behind a pinned digest of an index or manifest.
func (r *registry) resolve(ctx context.Context, tag, pinned string) (*Release, error) {
	ref := tag
	if pinned != "" {
		ref = pinned
	}
	data, digest, err := r.document(ctx, "manifests/"+ref, acceptManifests, pinned)
	if err != nil {
		return nil, err
	}
	rel := &Release{Index: digest, Image: digest}
	var doc document
	if err = json.Unmarshal(data, &doc); err != nil || doc.SchemaVersion != 2 {
		return nil, errors.New("이미지 목록의 형식을 알 수 없습니다")
	}
	if len(doc.Manifests) > 0 {
		var found *descriptor
		for i, m := range doc.Manifests {
			if m.Platform != nil && m.Platform.OS == "linux" && m.Platform.Architecture == "arm64" {
				found = &doc.Manifests[i]
				break
			}
		}
		if found == nil {
			return nil, errors.New("linux/arm64 이미지가 없습니다")
		}
		if err = found.check(); err != nil {
			return nil, err
		}
		if data, rel.Image, err = r.document(ctx, "manifests/"+found.Digest, acceptManifests, found.Digest); err != nil {
			return nil, err
		}
		doc = document{}
		if err = json.Unmarshal(data, &doc); err != nil || doc.SchemaVersion != 2 || len(doc.Manifests) > 0 {
			return nil, errors.New("이미지 목록의 형식을 알 수 없습니다")
		}
	}
	if len(doc.Layers) == 0 || len(doc.Layers) > maxLayers {
		return nil, fmt.Errorf("이미지의 계층 수가 올바르지 않습니다 (%d개)", len(doc.Layers))
	}
	for _, l := range doc.Layers {
		if err = l.check(); err != nil {
			return nil, err
		}
		if _, err = codecOf(l.MediaType); err != nil {
			return nil, err
		}
		if rel.Download += l.Size; rel.Download > maxDownload || l.Size > maxDownload {
			return nil, errors.New("이미지가 예상보다 너무 큽니다")
		}
	}
	if err = doc.Config.check(); err != nil {
		return nil, err
	}
	if data, _, err = r.document(ctx, "blobs/"+doc.Config.Digest, "", doc.Config.Digest); err != nil {
		return nil, err
	}
	if err = json.Unmarshal(data, &rel.config); err != nil {
		return nil, fmt.Errorf("이미지 설정 오류: %w", err)
	}
	if rel.config.OS != "linux" || rel.config.Architecture != "arm64" {
		return nil, errors.New("linux/arm64 이미지가 아닙니다")
	}
	if len(rel.config.RootFS.DiffIDs) != len(doc.Layers) {
		return nil, errors.New("이미지 설정과 계층 수가 다릅니다")
	}
	rel.layers, rel.Created = doc.Layers, rel.config.Created
	rel.Version = tag
	for _, label := range []string{"io.hass.version", "org.opencontainers.image.version"} {
		if v := rel.config.Config.Labels[label]; v != "" {
			rel.Version = v
			break
		}
	}
	if rel.Version = cleanVersion(rel.Version); rel.Version == "" {
		rel.Version = "unknown"
	}
	return rel, nil
}

// cleanVersion keeps what may stand in ha.txt and on the TV's screen.
func cleanVersion(s string) string {
	s = strings.Map(func(c rune) rune {
		if c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.ContainsRune("._+-", c) {
			return c
		}
		return -1
	}, s)
	return s[:min(len(s), 40)]
}

// fetch downloads one layer into dir and returns its path. A finished file is checked and used again;
// an unfinished one is continued.
func (r *registry) fetch(ctx context.Context, d descriptor, dir string, progress func(done int64)) (string, error) {
	path := filepath.Join(dir, "sha256-"+strings.TrimPrefix(d.Digest, "sha256:"))
	if sum, n, err := hashFile(ctx, path); err == nil && n == d.Size && "sha256:"+sum == d.Digest {
		progress(d.Size)
		return path, nil
	}
	part := path + ".part"
	bad := 0
	err := r.retry(ctx, func() error {
		if err := r.fetchPart(ctx, d, part, progress); err != nil {
			return err
		}
		sum, n, err := hashFile(ctx, part)
		if err == nil && (n != d.Size || "sha256:"+sum != d.Digest) {
			// Complete but wrong: start over once, in case an old partial file was the cause.
			os.Remove(part)
			if bad++; bad == 2 {
				return errStatus{"내려받은 파일", "SHA-256 불일치"}
			}
			return errors.New("내려받은 파일의 SHA-256이 다릅니다")
		}
		return err
	})
	if err != nil {
		return "", err
	}
	return path, os.Rename(part, path)
}

func (r *registry) fetchPart(ctx context.Context, d descriptor, part string, progress func(int64)) error {
	f, err := os.OpenFile(part, os.O_RDWR|os.O_CREATE, 0o600)
	if err != nil {
		return errStatus{"임시 파일", err.Error()}
	}
	defer f.Close()
	have, err := f.Seek(0, io.SeekEnd)
	if err != nil {
		return err
	}
	if have == d.Size {
		return nil
	}
	if have > d.Size {
		have = 0
	}
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	resp, err := r.open(ctx, "blobs/"+d.Digest, "", have)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusRequestedRangeNotSatisfiable {
		f.Truncate(0)
		return errors.New("이어받을 수 없어 처음부터 받습니다")
	}
	if err = checkStatus("다운로드", resp); err != nil {
		return err
	}
	if resp.StatusCode != http.StatusPartialContent ||
		!strings.HasPrefix(resp.Header.Get("Content-Range"), fmt.Sprintf("bytes %d-", have)) {
		have = 0 // the whole file comes, whatever was asked for
		if resp.StatusCode == http.StatusPartialContent {
			f.Truncate(0)
			return errors.New("서버가 다른 구간을 보냈습니다")
		}
	}
	if err = f.Truncate(have); err != nil {
		return err
	}
	if _, err = f.Seek(have, io.SeekStart); err != nil {
		return err
	}
	watchdog := time.AfterFunc(stall, cancel) // a connection that is open but silent
	defer watchdog.Stop()
	buf := make([]byte, 256<<10)
	body := io.LimitReader(resp.Body, d.Size-have+1)
	for {
		n, e := body.Read(buf)
		if n > 0 {
			watchdog.Reset(stall)
			if have+int64(n) > d.Size {
				f.Truncate(0)
				return errStatus{"다운로드", "크기가 목록과 다릅니다"}
			}
			if _, err = f.Write(buf[:n]); err != nil {
				return errStatus{"임시 파일", err.Error()}
			}
			have += int64(n)
			progress(have)
		}
		if e == io.EOF {
			break
		}
		if e != nil {
			return e
		}
	}
	if have != d.Size {
		return io.ErrUnexpectedEOF
	}
	return f.Sync()
}

func hashFile(ctx context.Context, path string) (string, int64, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", 0, err
	}
	defer f.Close()
	h := sha256.New()
	n, err := copyContext(ctx, h, f, nil)
	return hex.EncodeToString(h.Sum(nil)), n, err
}

// copyContext is io.Copy that stops when ctx ends and reports the bytes so far.
func copyContext(ctx context.Context, dst io.Writer, src io.Reader, progress func(int64)) (n int64, err error) {
	buf := make([]byte, 1<<20)
	for {
		if err = ctx.Err(); err != nil {
			return n, err
		}
		got, e := src.Read(buf)
		if got > 0 {
			if _, err = dst.Write(buf[:got]); err != nil {
				return n, err
			}
			n += int64(got)
			if progress != nil {
				progress(n)
			}
		}
		if e == io.EOF {
			return n, nil
		}
		if e != nil {
			return n, e
		}
	}
}
