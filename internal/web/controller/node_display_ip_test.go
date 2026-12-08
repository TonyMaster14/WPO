package controller

import (
	"context"
	"testing"
)

func TestResolveNodeDisplayIPLiteral(t *testing.T) {
	for _, tc := range []struct{ address, want string }{
		{"192.0.2.10", "192.0.2.10"},
		{"[2001:db8::1]", "2001:db8::1"},
		{" 198.51.100.2 ", "198.51.100.2"},
	} {
		if got := resolveNodeDisplayIP(context.Background(), tc.address); got != tc.want {
			t.Errorf("resolveNodeDisplayIP(%q) = %q; want %q", tc.address, got, tc.want)
		}
	}
}
