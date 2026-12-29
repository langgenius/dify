//go:build interop

package worker

import (
	"context"
	"encoding/json"
	"fmt"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
)

const minimalEchoDSL = `version: "0.1.5"
kind: app
app:
  mode: workflow
  name: echo
workflow:
  graph:
    nodes:
      - id: start
        data:
          type: start
          title: Start
          variables:
            - variable: x
              label: X
              type: text-input
              required: true
      - id: end
        data:
          type: end
          title: End
          outputs:
            - variable: out
              value_selector: ["start", "x"]
    edges:
      - id: e1
        source: start
        target: end
`

func runEcho(t *testing.T, pool *Pool, id string, val string, dsl []byte) (map[string]any, int64, error) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req := &app.InvokeRequest{
		RunId:      id,
		AppId:      "app-reuse-test",
		InlineDsl:  dsl,
		InputsJson: []byte(fmt.Sprintf(`{"x":%q}`, val)),
	}
	raw, err := pool.Run(ctx, req, nil, func(string, []byte) {}, func() error { return nil })
	pid := pool.lastPID.Load()
	if err != nil {
		return nil, pid, err
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("invalid json output %q: %v", raw, err)
	}
	return out, pid, nil
}

func TestWorkerPoolReuseMaxRunsAndDirtyRetirement(t *testing.T) {
	// 1. Clean runs reuse the same PID up to maxRuns=3, then retire on the 4th run.
	pool, err := StartWithMaxRuns("python", 1, 0, 3)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	var pids []int64
	for i := 1; i <= 4; i++ {
		val := fmt.Sprintf("val-%d", i)
		out, pid, err := runEcho(t, pool, fmt.Sprintf("clean-%d", i), val, []byte(minimalEchoDSL))
		if err != nil {
			t.Fatalf("run %d failed: %v", i, err)
		}
		if out["out"] != val {
			t.Fatalf("run %d output mismatch: got %v, want %q", i, out, val)
		}
		pids = append(pids, pid)
	}
	if pids[0] != pids[1] || pids[1] != pids[2] {
		t.Fatalf("expected clean runs 1..3 to reuse one worker PID, got %v", pids)
	}
	if pids[3] == pids[2] {
		t.Fatalf("expected worker to retire after maxRuns=3, got same PID %d", pids[3])
	}

	// 2. Dirty/failed run retires the worker immediately even before maxRuns.
	dirtyPool, err := StartWithMaxRuns("python", 1, 0, 10)
	if err != nil {
		t.Fatal(err)
	}
	defer dirtyPool.Close()

	_, pidBefore, err := runEcho(t, dirtyPool, "before-fail", "ok", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	_, pidFail, err := runEcho(t, dirtyPool, "bad-dsl", "bad", []byte("not: [valid"))
	if err == nil {
		t.Fatal("expected invalid DSL run to fail")
	}
	if pidFail != pidBefore {
		t.Fatalf("expected failing run to hit reused worker %d, got %d", pidBefore, pidFail)
	}
	outAfter, pidAfter, err := runEcho(t, dirtyPool, "after-fail", "recovered", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatalf("run after failure failed: %v", err)
	}
	if outAfter["out"] != "recovered" {
		t.Fatalf("unexpected output after recovery: %v", outAfter)
	}
	if pidAfter == pidBefore {
		t.Fatalf("expected failed worker PID %d to retire immediately, but it was reused", pidBefore)
	}

	// 3. maxRuns=1 preserves strict single-use behavior.
	singlePool, err := StartWithMaxRuns("python", 1, 0, 1)
	if err != nil {
		t.Fatal(err)
	}
	defer singlePool.Close()

	_, s1, err := runEcho(t, singlePool, "single-1", "a", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	_, s2, err := runEcho(t, singlePool, "single-2", "b", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	if s1 == s2 {
		t.Fatalf("expected maxRuns=1 to retire after each run, got same PID %d", s1)
	}
}
