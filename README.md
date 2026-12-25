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
- [QuePaxa recovery](https://github.com/gkze/antfly/tree/carry/patches/quepaxa-recovery)
  lets an existing voter rejoin a published restore while its local indexes catch up.

## Distributed recovery

On the two-patch stack, an immediate QuePaxa data restart could exit with
`RestoreValidationPending` after a successful restore. The owner status check
first authenticates the durable restore scope. For validated and published
images it then checks replica-local indexes. The mount path treated a pending
index check as a fatal error, preventing the voter from rejoining for replay
and maintenance.

The third patch handles this result only on recovery of an already published
assignment with an existing image and an applied checkpoint beyond the initial
barrier. It does not acknowledge validation, change the publication gate, or
suppress scope mismatch, missing-image or corruption errors.

The [regression test](qualification/test_memory_recovery.py) uses three metadata
and three data nodes. It backs up a Memory space, deletes it, restores it under
a fresh table ID and waits for restore progress to clear. It runs both
metadata-first and data-first restart sequences without a settling delay.
The latter restarts the data nodes twice. Both check the restored fact through
each voter endpoint, perform another write, verify direct document access is
denied and take a new backup. Capture retries transient errors up to five times.
This test runs separately from the Carry Memory suite.

To run it in a disposable checkout with Zig 0.17.0 and uv installed, use the
combined branch after promotion. For the failing baseline, replace
`origin/gkze/patches` with `30b2187a02809864c915a41e6b062aed6694e02e` in the
checkout command.

```sh
git clone https://github.com/gkze/antfly.git antfly-recovery
cd antfly-recovery
git switch --detach origin/gkze/patches
git show origin/carry/control:qualification/test_memory_recovery.py > zig/e2e/antfly/test_memory_recovery.py
cd zig
zig build antfly -Doptimize=fast -j5
export ANTFLY_BIN="$PWD/zig-out/bin/antfly" ANTFLY_E2E_QUEPAXA=1
cd e2e/antfly
uv run --frozen pytest -q -s test_memory_recovery.py
```
