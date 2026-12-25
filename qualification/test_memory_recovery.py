import time
from pathlib import Path

import pytest
import requests
from test_backup_restore import (
    BACKUP_CONNECTION,
    _file_location,
    both_replication_backends,
    three_by_three_backup_cluster,  # noqa: F401 - registered pytest fixture
)


@both_replication_backends
@pytest.mark.parametrize("backup_format", ["native", "portable"])
@pytest.mark.parametrize(
    "restart_order",
    [(True, False), (False, True, False)],
    ids=["metadata-first", "data-first"],
)
def test_memory_cold_recovery(
    three_by_three_backup_cluster,  # noqa: F811
    backup_format,
    restart_order,
):
    cluster = three_by_three_backup_cluster
    with requests.Session() as client:
        client.headers["Connection"] = "close"
        spaces = "/memory/v1/spaces"
        space = spaces + "/notes"

        def memory(method, path, key, body=None, voter=0, expected=(200, 201)):
            deadline = time.monotonic() + 75
            while True:
                r = client.request(
                    method,
                    cluster.data_urls[voter] + path,
                    json=body,
                    headers={"Idempotency-Key": key},
                    timeout=20,
                )
                if r.status_code in expected:
                    return r.json() if r.content else {}
                if method == "DELETE" and r.status_code == 409:
                    live = memory("GET", space, "reread")["state"]
                    assert live["table_id"] == body["table_id"]
                    body["expected_revision"] = live["revision"]
                    key = "delete-" + str(live["revision"])
                if (
                    r.status_code not in (503, 504, 409, 404)
                    or time.monotonic() > deadline
                ):
                    pytest.fail(
                        f"{method} {path} {r.status_code} {r.text[:240]} {cluster.debug_logs()[-2400:]}"
                    )
                print("waiting", method, path, r.status_code, r.text[:120], flush=True)
                time.sleep(0.5)

        memory("POST", spaces, "create-notes", {"space": "notes"})
        memory(
            "POST",
            space + "/observations",
            "fact",
            {
                "evidence": [{"id": "e", "text": "A uses B"}],
                "assertions": [
                    {
                        "id": "f",
                        "subject": "A",
                        "predicate": "uses",
                        "value": "B",
                        "statement": "A uses B",
                        "evidence": [{"id": "e"}],
                    }
                ],
            },
        )
        before = memory("GET", space, "inspect")["state"]
        repo = Path(cluster.root) / "memory-backup"
        repo.mkdir()

        def capture(prefix):
            args = {"location": _file_location(repo), "connection": BACKUP_CONNECTION}
            for i in range(5):
                args["backup_id"] = f"{prefix}-{i}"
                backup_url = cluster.backup_url(timeout_s=30)
                result = client.post(
                    backup_url + "/backup",
                    json={**args, "format": backup_format},
                    timeout=60,
                )
                print(
                    "backup",
                    cluster.backend,
                    backup_format,
                    result.status_code,
                    result.text[:300],
                    flush=True,
                )
                if result.status_code not in (500, 503, 504):
                    break
                time.sleep(2)
            assert (
                result.status_code == 200 and result.json()["status"] == "completed"
            ), cluster.debug_logs()[-3000:]
            assert len(result.json()["tables"]) == 1
            return args

        args = capture("memory")
        current = memory("GET", space, "current")["state"]
        assert current["table_id"] == before["table_id"]
        print(
            "pre-backup, pre-delete revisions",
            before["revision"],
            current["revision"],
            flush=True,
        )
        memory(
            "DELETE",
            space,
            "delete",
            {"table_id": before["table_id"], "expected_revision": current["revision"]},
        )
        memory("GET", space, "gone", expected=(404,))
        print("deleted original space", flush=True)
        url = cluster.metadata_public_urls[
            cluster.wait_for_metadata_work_owner(timeout_s=30)
        ]
        response = client.post(
            url + "/restore",
            json={**args, "restore_mode": "fail_if_exists"},
            headers={"Idempotency-Key": "memory-restore"},
            timeout=30,
        )
        assert response.status_code == 202, response.text
        job = response.json()
        print("admitted", job["job_id"], flush=True)
        deadline = time.monotonic() + 100
        while (
            job["phase"] not in ("failed", "succeeded", "cancelled")
            and time.monotonic() < deadline
        ):
            time.sleep(0.5)
            response = client.get(url + "/restore/jobs/" + job["job_id"], timeout=10)
            if response.status_code == 503:
                url = cluster.metadata_public_urls[
                    cluster.wait_for_metadata_work_owner(timeout_s=30)
                ]
                continue
            assert response.ok, (response.status_code, response.text[:240])
            job = response.json()
        print("restore", job["phase"], job.get("error"), flush=True)
        assert job["phase"] == "succeeded", (job, cluster.debug_logs()[-3200:])
        after = memory("GET", space, "restored", voter=1)["state"]
        assert after["table_id"] != before["table_id"]
        print("restored revision", after["revision"], flush=True)
        assert after["revision"] >= before["revision"]
        cluster.table_ids["memory_notes"] = after["table_id"]
        deadline = time.monotonic() + 90
        while not cluster.restore_progress_cleared("memory_notes"):
            assert time.monotonic() < deadline, "restore progress still visible"
            time.sleep(0.5)
        print("restore progress cleared", flush=True)
        for step, metadata in enumerate(restart_order):
            cluster.restart_cold_majority(metadata=metadata)
            cluster.restart_crashed_node(metadata=metadata, index=0)
            for voter in range(3):
                observed = memory("GET", space, "cold", voter=voter)["state"]
                assert observed["table_id"] == after["table_id"]
                recalled = memory(
                    "POST", space + "/recall", f"read-{step}-{voter}", {}, voter=voter
                )
                assert (
                    recalled["items"][0]["memory"]["assertion"]["statement"]
                    == "A uses B"
                )
            print(
                "cold recovery",
                "metadata" if metadata else "data",
                "read OK",
                flush=True,
            )
        memory(
            "POST",
            space + "/observations",
            "next",
            {"evidence": [{"id": "next", "text": "C"}]},
            voter=2,
        )
        assert memory("GET", space, "updated")["state"]["revision"] > after["revision"]
        denied = client.get(
            cluster.data_api_urls[0] + "/tables/memory_notes/documents/control",
            timeout=10,
        )
        assert denied.status_code == 403, denied.status_code
        print("post-restart write and ownership OK", flush=True)
        capture("recovered")
