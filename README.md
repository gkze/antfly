# Antfly with Carry

Use [gkze/patches](https://github.com/gkze/antfly/tree/gkze/patches) for the combined source.
This default branch holds the [Carry configuration](.carry/config.json) and qualification tools.
The [manual workflow](https://github.com/gkze/antfly/actions/workflows/carry.yml)
refreshes against [Antfly main](https://github.com/antflydb/antfly/tree/main)
and runs the Zig Memory suite. Enable **promote** to publish the verified result.
The combined branch excludes upstream GitHub workflows.

- [Memory restore](https://github.com/gkze/antfly/tree/carry/patches/memory-restore)
  preserves table ownership and rebinds Memory control rows to the restored table.
  Take a fresh backup with the patch. Older manifests lack the ownership information.
- [Entity reconciliation](https://github.com/gkze/antfly/tree/carry/patches/memory-identity-budget)
  retains a 256-assertion budget per canonical group and caps an atomic publication
  at 4,096 distinct assertions.

## Distributed recovery

**Immediate QuePaxa data-node restart can fail after a successful Memory restore.**
Even after restore progress cleared, data startup returned
`RestoreValidationPending`. Waiting 20 seconds before starting the restart
sequence passed in one run for both formats. That delay provides no readiness guarantee.

Observed with Zig 0.17.0 in fast mode on macOS arm64 at
[5785366a](https://github.com/gkze/antfly/commit/5785366a3dc99756dd65812d8f744450c958caca),
the isolated restore patch on upstream 38e1af4a.

| Backend | Backup | Metadata restart and read | Data restart, read, write and access check |
| --- | --- | --- | --- |
| Raft | Native | Passed | Passed |
| Raft | Portable | Passed | Passed |
| QuePaxa | Native | Passed | Failed at startup |
| QuePaxa | Portable | Passed | Failed at startup |

The [diagnostic test](qualification/test_memory_recovery.py) uses three metadata
and three data nodes. It retries backup creation, deletes the original space,
restores it under a new table ID and restarts each role in turn. It runs
separately from the Carry verification gate.

To reproduce in a disposable clone with Zig 0.17.0 and uv installed, run:

```sh
git clone https://github.com/gkze/antfly.git antfly-recovery
cd antfly-recovery
git switch --detach 5785366a3dc99756dd65812d8f744450c958caca
git show origin/carry/control:qualification/test_memory_recovery.py > zig/e2e/antfly/test_memory_recovery.py
cd zig
zig build antfly -Doptimize=fast -j5
export ANTFLY_BIN="$PWD/zig-out/bin/antfly" ANTFLY_E2E_QUEPAXA=1
cd e2e/antfly
uv run --frozen pytest -q -s test_memory_recovery.py
```
