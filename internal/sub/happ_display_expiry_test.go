package sub

import (
	"fmt"
	"testing"
	"time"
)

func TestHappDisplayUserinfo(t *testing.T) {
	now := time.Date(2026, 12, 8, 12, 0, 0, 0, time.UTC)
	cutoff := now.AddDate(0, 6, 0).Unix()
	for _, tc := range []struct {
		name string
		expire int64
		want int64
		omit bool
	}{
		{"long term", cutoff + 1, 0, true},
		{"six months", cutoff, cutoff, false},
		{"short term", cutoff - 1, cutoff - 1, false},
		{"expired", now.Unix() - 1, now.Unix() - 1, false},
		{"unlimited", 0, 0, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			header := fmt.Sprintf("upload=17; download=42; total=100; expire=%d", tc.expire)
			want := fmt.Sprintf("upload=17; download=42; total=100; expire=%d", tc.want)
			if tc.omit {
				want = "upload=17; download=42; total=100"
			}
			if got := happDisplayUserinfo(header, now); got != want {
				t.Fatalf("got %q; want %q", got, want)
			}
		})
	}
}
