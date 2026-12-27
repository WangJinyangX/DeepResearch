import gzip
import hashlib
import io
import json
import subprocess
import tarfile

import pytest

from scripts import build_grafana_20261211 as build


def publisher_archive(content=b'package main', mtime=1):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        root = tarfile.TarInfo('grafana-fixed')
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        file = tarfile.TarInfo('grafana-fixed/main.go')
        file.size = len(content)
        tar.addfile(file, io.BytesIO(content))
    return gzip.compress(buf.getvalue(), mtime=mtime)


@pytest.mark.parametrize('kind', ['network', 'local-repack'])
def test_complete_official_source_published_only_after_verification(tmp_path, monkeypatch, kind):
    source = tmp_path / 'trusted.gz'
    source.write_bytes(publisher_archive())
    expected = build.tree_fingerprint(source)
    monkeypatch.setattr(build, 'SOURCE_TREE', expected)
    payload = publisher_archive(mtime=7)

    def fetch(argv, *, check):
        assert kind == 'network' and check
        assert argv[0] == 'curl' and argv.count(build.SOURCE_URL) == 1
        assert argv[argv.index('--proto') + 1] == argv[argv.index('--proto-redir') + 1] == '=https'
        assert '--continue-at' not in argv and '--range' not in argv
        assert argv[argv.index('--max-time') + 1] == '600'
        assert argv[argv.index('--retry') + 1] == '1'
        assert argv[argv.index('--speed-time') + 1] == '120'
        assert int(argv[argv.index('--max-filesize') + 1]) == 60 * 1024 * 1024
        (out / 'source-input' / 'source.tar.gz.partial').write_bytes(payload)
        assert not (out / 'source-input' / 'source.tar.gz').exists()

    monkeypatch.setattr(build.subprocess, 'run', fetch)
    out = tmp_path / 'build'
    out.mkdir()
    source.write_bytes(payload)
    folder, modules = build.prepare(out, source if kind == 'local-repack' else None, tmp_path / 'modules')
    assert modules == tmp_path / 'modules'
    assert (folder / 'source.tar.gz').read_bytes() == payload
    assert not (folder / 'source.tar.gz.partial').exists()
    assert json.loads((out / 'source-receipts' / 'source.json').read_bytes()) == {
        'official_source_url': build.SOURCE_URL, 'upstream_commit': build.COMMIT,
        'archive_bytes': len(payload), 'archive_sha256': hashlib.sha256(payload).hexdigest(),
        'source_members': expected[0], 'source_tree_sha256': expected[1],
    }


@pytest.mark.parametrize('case', ['timeout', 'empty', 'oversize', 'wrong-tree', 'short-gzip'])
def test_rejected_source_never_materializes_an_input_or_receipt(tmp_path, monkeypatch, case):
    original = publisher_archive()
    input_file = tmp_path / 'original.gz'
    input_file.write_bytes(original)
    monkeypatch.setattr(build, 'SOURCE_TREE', build.tree_fingerprint(input_file))
    if case == 'oversize':
        monkeypatch.setattr(build, 'SOURCE_MAX_BYTES', len(original) - 1)
    response = {'empty': b'', 'wrong-tree': publisher_archive(b'different'),
                'short-gzip': original[:-6]}.get(case, original)

    def fetch(argv, *, check):
        assert check
        (tmp_path / 'source-input' / 'source.tar.gz.partial').write_bytes(response)
        if case == 'timeout':
            raise subprocess.CalledProcessError(28, argv)

    monkeypatch.setattr(build.subprocess, 'run', fetch)
    with pytest.raises((ValueError, EOFError, gzip.BadGzipFile, tarfile.ReadError, subprocess.CalledProcessError)):
        build.prepare(tmp_path, None, tmp_path / 'modules')
    assert not list((tmp_path / 'source-input').iterdir())
    assert not list((tmp_path / 'source-receipts').iterdir())
