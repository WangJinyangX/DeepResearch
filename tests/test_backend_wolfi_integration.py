import io
import json
import hashlib
import tarfile
import subprocess
import sys
import time
from threading import Timer
from pathlib import Path

import pytest
import yaml

from scripts import check_backend_wolfi_runtime as gate, verify_runtime_source as source

ROOT = Path(__file__).resolve().parents[1]


class ComposeLoader(yaml.SafeLoader):
    pass


def compose_tag(loader, node):
    if isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    elif isinstance(node, yaml.MappingNode):
        value = loader.construct_mapping(node, deep=True)
    elif isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    else:
        raise ValueError('Unexpected Compose tag node')
    return node.tag, value


for tag in ('!reset', '!override'):
    ComposeLoader.add_constructor(tag, compose_tag)


def test_current_shell_free_backend_is_fixed_and_all_health_roles_are_explicit():
    recipe = (ROOT / 'business-backend/Dockerfile').read_text()
    assert 'FROM maven:3.10.3-eclipse-temurin-21-alpine@sha256:b89cbcae2f19f63762f2d10964c2e3d87000ad8532ff04c4cebc19ef0d115f2e AS build' in recipe
    assert 'FROM scratch\nCOPY --from=backend-wolfi-runtime-builder /out/rootfs/ /' in recipe
    assert 'wolfi_backend_build.py verify-apko' in recipe
    assert 'wolfi_backend_build.py materialize' in recipe
    assert 'USER 65532:65532' in recipe
    assert 'runtime/HealthProbe.java runtime/HealthProbeTest.java' in recipe
    assert 'sha256sum pom.xml Dockerfile maven-container-settings.xml' in recipe
    assert 'RUN --network=none' in recipe and 'HealthProbeTest' in recipe
    assert 'ENTRYPOINT ["/usr/bin/java", "-XX:MaxRAMPercentage=75", "-jar", "/app/app.jar"]' in recipe
    assert 'AS retained-busybox' not in recipe and 'COPY --from=backend-busybox-fix' not in recipe
    expected={'compose.yaml':'ready-and-health', 'deployment/compose/compose.cloud.yaml':'ready',
              'deployment/compose/compose.performance.yaml':'ready'}
    paths=[*expected,'deployment/compose/compose.replicas.yaml']
    for path in paths:
        services = yaml.load((ROOT / path).read_text(), Loader=ComposeLoader)['services']
        found=[]
        for name, spec in services.items():
            health=spec.get('healthcheck',{})
            cmd=health.get('test',[]) if isinstance(health,dict) else []
            if isinstance(cmd,list) and 'HealthProbe' in cmd:
                found.append(name)
                assert cmd == ['CMD','/usr/bin/java','-cp','/app/runtime-probe','HealthProbe','8080',expected[path]]
        assert found == (['backend'] if path in expected else [])


def make_tar(items):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as tar:
        for name, content, link in items:
            row=tarfile.TarInfo(name)
            if link:
                row.type=tarfile.SYMTYPE
                row.linkname=link
                tar.addfile(row)
            else:
                row.size=len(content)
                tar.addfile(row,io.BytesIO(content))
    stream.seek(0)
    return stream


def test_exact_stream_content_and_hash_without_runtime_shell():
    assert source.copy_one_file(make_tar([('app.jar',b'jar',None)]),'app.jar',limit=1024)==hashlib.sha256(b'jar').hexdigest()
    assert source.copy_one_file(make_tar([('text',b'text',None)]),'text',limit=4,need_bytes=True)==b'text'


@pytest.mark.parametrize('items,name,limit', [([('wrong',b'jar',None)],'app.jar',100),
    ([('app.jar',b'too large',None)],'app.jar',1),([('app.jar',b'','/target')],'app.jar',100),
    ([('app.jar',b'a',None),('unexpected',b'b',None)],'app.jar',100),([('../app.jar',b'a',None)],'app.jar',100)])
def test_runtime_copy_rejects_unexpected_payload(items,name,limit):
    with pytest.raises(ValueError):
        source.copy_one_file(make_tar(items),name,limit=limit)


def test_partial_runtime_archive_rejected():
    stream=make_tar([('app.jar',b'data',None)]).getvalue()[:513]
    with pytest.raises((ValueError,tarfile.TarError)):
        source.copy_one_file(io.BytesIO(stream),'app.jar',limit=100)


def test_empty_or_duplicate_runtime_source_manifests_are_rejected():
    digest=hashlib.sha256(b'x').hexdigest()
    line=(digest+'  runtime/HealthProbe.java\n').encode()
    assert source.parse_manifest(line)=={'runtime/HealthProbe.java':digest}
    for raw in (b'',line+line,b'bad  name\n',(digest+'  ../wrong\n').encode()):
        with pytest.raises(ValueError):
            source.parse_manifest(raw)


def test_actual_synthetic_copy_watchdog_kills_only_its_own_blocked_child(monkeypatch):
    original=subprocess.Popen
    children=[]
    def spawn(args,**kwargs):
        assert args[:2]==['docker','cp']
        process=original([sys.executable,'-c','import time; time.sleep(8)'],**kwargs)
        children.append(process)
        return process
    monkeypatch.setattr(source.subprocess,'Popen',spawn)
    monkeypatch.setattr(source,'Timer',lambda _timeout,target:Timer(0.2,target))
    start=time.monotonic()
    with pytest.raises(RuntimeError,match='whole-operation timeout'):
        source.backend_file('synthetic-no-docker','/app/source-fingerprint.txt',limit=4096,need_bytes=True)
    assert len(children)==1 and children[0].poll() is not None and time.monotonic()-start<4


@pytest.mark.parametrize("case", ["success","body-failure","ambiguous-create","create-wrong-id",
    "wrong-label","wrong-image","running","wrong-network","cleanup-failure"])
def test_exact_owned_audit_container_lifecycle_is_fail_closed(monkeypatch, case):
    # Pure synthetic Docker metadata. The real Docker daemon is never called.
    img = "sha256:" + "a"*64
    cid = "b"*64
    state = {"name": None, "owner": None, "calls": [], "removed": False}

    def fake_run(args, *, timeout=30):
        assert args[0] == "docker" and timeout == 30
        state["calls"].append(tuple(args))
        cmd = args[1]
        if cmd == "create":
            assert args[2] == "--name" and args[4] == "--label"
            name = args[3]
            owner = args[5].split("=",1)[1]
            assert args[5].startswith(gate.AUDIT_LABEL+"=") and name.endswith(owner)
            assert args[6:] == ["--network", "none", "--entrypoint", "/usr/bin/java", img]
            state.update(name=name, owner=owner)
            if case == "ambiguous-create":
                raise gate.native.NativeGateError("synthetic acknowledgement failure")
            return (("c"*64 if case == "create-wrong-id" else cid)+"\n").encode()
        if cmd == "inspect":
            assert args[2:4] == ["--type","container"] and args[4] in [state["name"],cid]
            row={"Id":cid,"Name":"/"+state["name"],"Image":img,
                 "Config":{"Labels":{gate.AUDIT_LABEL:state["owner"]}},
                 "State":{"Running":False,"Status":"created"},"HostConfig":{"NetworkMode":"none"}}
            if case == "wrong-label":
                row["Config"]["Labels"][gate.AUDIT_LABEL]="other"
            if case == "wrong-image":
                row["Image"]="sha256:"+"d"*64
            if case == "running":
                row["State"]["Running"]=True
            if case == "wrong-network":
                row["HostConfig"]["NetworkMode"]="bridge"
            return json.dumps([row]).encode()
        if cmd == "rm":
            assert args == ["docker","rm",cid]
            if case == "cleanup-failure":
                raise gate.native.NativeGateError("synthetic cleanup failure")
            state["removed"]=True
            return cid.encode()
        raise AssertionError("unexpected real operation")

    monkeypatch.setattr(gate.native, "run", fake_run)
    def use():
        with gate.stopped_audit_container(img) as received:
            assert received == cid
            if case == "body-failure":
                raise ValueError("synthetic body failure")
    if case == "success":
        use()
    else:
        with pytest.raises(ValueError):
            use()
    assert state["removed"] == (case in {"success","body-failure","ambiguous-create","create-wrong-id"})
