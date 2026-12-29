package x402

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"reflect"
	"strings"
	"testing"
	"time"
)

type statementStore struct {
	ReplayStore
	rows  []SettlementRecord
	marks []string
}

func (s *statementStore) List(_ context.Context, status SettlementStatus) ([]SettlementRecord, error) {
	var out []SettlementRecord
	for _, r := range s.rows {
		if r.Status == status {
			out = append(out, r)
		}
	}
	return out, nil
}

func (s *statementStore) MarkReversed(_ context.Context, key, _ string, _ int64) error {
	for i, r := range s.rows {
		if r.ReplayKey == key && r.Status == StatusSettled {
			s.rows[i].Status = StatusReversed
			s.marks = append(s.marks, key)
			return nil
		}
	}
	return fmt.Errorf("unexpected reversal of %q", key)
}

type statementHTTP func(*http.Request) (*http.Response, error)

func (f statementHTTP) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

// Test assumption only. In this feed only the delayed receipt returns a 404.
type statementWait struct{ FacilitatorStatusClient }

func (w statementWait) TxStatus(ctx context.Context, id, network string) (TxReceiptStatus, error) {
	v, err := w.FacilitatorStatusClient.TxStatus(ctx, id, network)
	if err == nil && v.State == TxNotFound {
		v.State = TxPending
	}
	return v, err
}

func TestProviderStatement404(t *testing.T) {
	// Advance by statement date, even if the reconciler never requests a row again.
	rows := []struct{ id, amount, first, second string }{
		{"delayed", "700", "404", "confirmed"},
		{"cancelled", "200", "reversed", "reversed"},
		{"steady", "400", "confirmed", "confirmed"},
		{"waiting", "100", "pending", "confirmed"},
	}
	type totals struct {
		checked, confirmed, pending, reversed int
		credited, removed                     string
	}
	for _, tc := range []struct {
		name  string
		wait  bool
		want  [2]totals
		marks []string
	}{
		{"as_written", false, [2]totals{{4, 1, 1, 2, "400", "900"}, {2, 2, 0, 2, "500", "900"}}, []string{"delayed", "cancelled"}},
		{"assume_inconclusive", true, [2]totals{{4, 1, 2, 1, "400", "200"}, {3, 3, 0, 1, "1200", "200"}}, []string{"cancelled"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := &statementStore{}
			for _, r := range rows {
				s.rows = append(s.rows, SettlementRecord{ReplayKey: r.id, TxHash: r.id, FacilitatorID: "desk", Network: "fixture", Amount: r.amount, Status: StatusSettled})
			}
			for pass, want := range tc.want {
				var reads []string
				feed := statementHTTP(func(req *http.Request) (*http.Response, error) {
					for _, r := range rows {
						if req.Method != "GET" || req.URL.Path != "/tx/"+r.id {
							continue
						}
						reads = append(reads, r.id)
						state := [2]string{r.first, r.second}[pass]
						code, body := 200, fmt.Sprintf(`{"txHash":%q,"network":"fixture","state":%q}`, r.id, state)
						if state == "404" {
							code, body = 404, ""
						}
						return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader(body))}, nil
					}
					return nil, fmt.Errorf("unexpected request %s", req.URL.Path)
				})
				var client FacilitatorStatusClient = HTTPRemoteStatusClient{BaseURL: "https://desk.invalid", Client: &http.Client{Transport: feed}}
				if tc.wait {
					client = statementWait{client}
				}
				rep, err := ReconcileSettlements(context.Background(), s, map[string]FacilitatorStatusClient{"desk": client}, time.Unix(1700000000+int64(pass)*86400, 0))
				if err != nil {
					t.Fatal(err)
				}
				snapshot, err := json.Marshal(map[string]any{"case": tc.name, "pass": pass + 1, "reads": reads, "marksToDate": s.marks, "delayedStored": s.rows[0].Status, "report": rep})
				if err != nil {
					t.Fatal(err)
				}
				t.Logf("STATEMENT %s", snapshot)
				got := totals{rep.Checked, rep.Confirmed, rep.Pending, rep.Reversed, rep.ConfirmedAmountAtomic, rep.ReversedAmountAtomic}
				if got != want || rep.Unreachable != 0 || rep.ProviderNetAtomic != want.credited || !reflect.DeepEqual(s.marks, tc.marks) {
					t.Fatalf("pass %d: want %+v, net %s, unreachable 0, marks %v", pass+1, want, want.credited, tc.marks)
				}
				expected := []string{"delayed", "cancelled", "steady", "waiting"}
				if pass == 1 {
					expected = []string{"steady", "waiting"}
					if tc.wait {
						expected = append([]string{"delayed"}, expected...)
					}
				}
				if !reflect.DeepEqual(reads, expected) {
					t.Fatalf("read %v, want %v", reads, expected)
				}
			}
		})
	}
}
