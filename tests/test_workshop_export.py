import os
import uuid

import pytest

from app.runtime_workshop import import_changes


def test_import_changes_preserves_startup_but_filters_passwords():
    changes, expected = import_changes({
        "Env": ["PATH=/usr/bin", "VNC_PW=secret", "VNC_VIEW_ONLY_PW=secret", "API_TOKEN=secret"],
        "Entrypoint": ["/bin/sh", "-c"], "Cmd": ["echo hello"],
        "WorkingDir": "/home/user", "User": "1000", "ExposedPorts": {"6901/tcp": {}},
    })
    assert expected == ["PATH=/usr/bin"]
    assert all("secret" not in item.lower() for item in changes)
    assert 'ENTRYPOINT ["/bin/sh", "-c"]' in changes
    assert "USER 1000" in changes


@pytest.mark.skipif(not os.getenv("UNICORE_TEST_DOCKER"), reason="requires an explicitly enabled local Docker")
def test_export_excludes_mount_and_runtime_secrets():
    import docker
    client = docker.from_env()
    name = "uc-workshop-test-" + uuid.uuid4().hex
    volume = client.volumes.create(name=name, labels={"com.unicore.test": "workshop"})
    container = None
    try:
        base = client.images.get("alpine:latest")
        container = client.containers.create(
            base.id, name=name, network_disabled=True,
            environment={"UC_RUNTIME_SECRET": "must-not-persist"},
            volumes={volume.name: {"bind": "/workspace", "mode": "rw"}},
            command=["sh", "-c", "echo saved >/tmp/image-probe; echo private >/workspace/volume-probe"],
        )
        container.start()
        assert container.wait()["StatusCode"] == 0
        changes, _ = import_changes(base.attrs["Config"])
        client.api.import_image(src=container.export(), repository=name, tag="test",
                                changes=changes, stream_src=True)
        image = client.images.get(name + ":test")
        assert not any("UC_RUNTIME_SECRET" in x for x in image.attrs["Config"].get("Env", []))
        output = client.containers.run(image.id, ["sh", "-c",
            "cat /tmp/image-probe; test ! -e /workspace/volume-probe"],
            network_disabled=True, remove=True)
        assert output.strip() == b"saved"
    finally:
        if container:
            container.remove(force=True)
        volume.remove()
        try:
            client.images.remove(name + ":test", noprune=True)
        except docker.errors.ImageNotFound:
            pass
