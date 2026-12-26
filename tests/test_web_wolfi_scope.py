import hashlib
import io
import json
import struct
import tarfile
import unittest
from unittest.mock import patch

from frontend.docker.wolfi_build import BASE, KEY_NAME, exact_lock, INSTALLED_FIELDS
from scripts import check_web_wolfi_scope as scope
from scripts.check_web_wolfi_scope import (
    AUDIT_LABEL, copied_file, copied_runtime_keyring, verify_loaded_web_database, verify_standard_web_scope,
)


def copy_tar(name, content, *, mode=0o644):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as archive:
        entry = tarfile.TarInfo(name)
        entry.mode = mode
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))
    return buf.getvalue()


def copy_keyring(content, *, extra=False, symlink=False):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as archive:
        directory = tarfile.TarInfo('keys')
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        key = tarfile.TarInfo('keys/' + KEY_NAME)
        if symlink:
            key.type = tarfile.SYMTYPE
            key.linkname = 'other'
            archive.addfile(key)
        else:
            key.size = len(content)
            archive.addfile(key, io.BytesIO(content))
        if extra:
            archive.addfile(tarfile.TarInfo('keys/extra'), io.BytesIO())
    return buf.getvalue()


def synthetic_probe_materials():
    sources, official_notices = scope.probe_source_and_notice_hashes()
    binary = bytearray(128)
    binary[:6] = b'\x7fELF\x02\x01'
    struct.pack_into('<HHIQQQIHHHHHH', binary, 16, 2, 62, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    struct.pack_into('<I', binary, 64, 1)
    binary = bytes(binary)
    buildinfo = (scope.PROBE_BUILD_NAME + ': ' + scope.PROBE_GO_VERSION + '\n'
                 '\tpath\tcommand-line-arguments\n\tbuild\t-buildmode=exe\n'
                 '\tbuild\t-compiler=gc\n\tbuild\t-trimpath=true\n\tbuild\tCGO_ENABLED=0\n'
                 '\tbuild\tGOOS=linux\n\tbuild\tGOARCH=amd64\n').encode()
    deps = b'command-line-arguments false\nio true\nnet true\nnet/http true\nos true\nruntime true\n'
    content = {name: ('synthetic license: ' + name).encode() for name in official_notices}
    notices = {name: hashlib.sha256(value).hexdigest() for name, value in content.items()}
    tar = io.BytesIO()
    with tarfile.open(fileobj=tar, mode='w') as archive:
        for name, value in content.items():
            entry = tarfile.TarInfo(scope.NOTICE_ROOT + '/' + name)
            entry.size = len(value)
            archive.addfile(entry, io.BytesIO(value))
    hashes = {**sources, scope.PROBE_BUILD_NAME: hashlib.sha256(binary).hexdigest(),
              '/out/web-health-probe-buildinfo.txt': hashlib.sha256(buildinfo).hexdigest(),
              '/out/web-health-probe-stdlib.txt': hashlib.sha256(deps).hexdigest()}
    identity = ''.join(digest + '  ' + name + '\n' for name, digest in sorted(hashes.items())).encode()
    return sources, notices, binary, identity, buildinfo, deps, tar.getvalue()


def synthetic_go_scan():
    return {'Target': scope.HEALTH_PROBE.lstrip('/'), 'Class': 'lang-pkgs', 'Type': 'gobinary',
            'Packages': [{'Name': 'stdlib', 'Version': 'v' + scope.PROBE_GO_VERSION[2:]}]}



class ActualWebContract(unittest.TestCase):
    def setUp(self):
        self.signing_key = b'synthetic fixed signing key bytes'
        self.repository = (BASE + '\n').encode()
        key_patch = patch('frontend.docker.wolfi_build.KEY_SHA', hashlib.sha256(self.signing_key).hexdigest())
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.probe = synthetic_probe_materials()
        actual_sources, notices = self.probe[:2]
        source_patch = patch.object(scope, 'probe_source_and_notice_hashes', return_value=(actual_sources, notices))
        source_patch.start()
        self.addCleanup(source_patch.stop)

    def simulate(self, modify=False, mounts=False, bad_owner=False, bad_ack=False,
                 bad_repository=False, bad_key=False, extra_key=False, bad_probe=False):
        image_id = 'sha256:' + 'a' * 64
        diff_ids = ['sha256:' + 'b' * 64]
        container_id = 'c' * 64
        image = {'Id': image_id, 'Os': 'linux', 'Architecture': 'amd64',
                 'RootFS': {'Layers': diff_ids}, 'Config': {'Volumes': None}}
        container = {'Id': container_id, 'Image': image_id,
                     'State': {'Status': 'created', 'Running': False}, 'HostConfig': {'NetworkMode': 'none'}, 'Mounts': ['unexpected'] if mounts else []}
        lock = exact_lock()
        if modify:
            lock.pop(next(iter(lock)))
        db = ('\n\n'.join('\n'.join(k + ':' + row[k] for k in INSTALLED_FIELDS)
                          for row in lock.values()) + '\n\n').encode()
        commands = []

        def fake(args):
            commands.append(args)
            if args[:2] == ['image', 'inspect']:
                return json.dumps([image]).encode()
            if args[0] == 'create':
                assert args[1:2] == ['--name'] and args[3:4] == ['--label']
                name = args[2]
                owner = args[4].split('=',1)[1]
                assert args[4].startswith(AUDIT_LABEL + '=') and name.endswith(owner)
                assert args[5:] == ['--network','none','--entrypoint','/usr/bin/busybox',image_id,'true']
                container['Name'] = '/' + name
                container['Config'] = {'Labels': {AUDIT_LABEL: 'not-owned' if bad_owner else owner}}
                if bad_ack:
                    raise ValueError('synthetic missing create acknowledgement')
                return container_id.encode()
            if args[0] == 'inspect':
                return json.dumps([container]).encode()
            if args[:2] == ['cp', '-L']:
                if args[2].endswith('/installed'):
                    return copy_tar('installed', db)
                if args[2].endswith('/os-release'):
                    return copy_tar('os-release', b'ID=wolfi\n')
                raise AssertionError(args)
            if args == ['cp', container_id + ':/etc/apk/repositories', '-']:
                return copy_tar('repositories', b'/work/wolfi-snapshot\n' if bad_repository else self.repository)
            if args == ['cp', container_id + ':' + scope.HEALTH_PROBE, '-']:
                return copy_tar('deepresearch-web-health-probe', b'wrong' if bad_probe else self.probe[2], mode=0o755)
            for i, filename in enumerate(('web-health-probe-identity.txt', 'web-health-probe-buildinfo.txt',
                                           'web-health-probe-stdlib.txt'), 3):
                if args == ['cp', container_id + ':/etc/deepresearch/' + filename, '-']:
                    return copy_tar(filename, self.probe[i])
            if args == ['cp', container_id + ':' + scope.PROBE_NOTICE_PATH, '-']:
                return self.probe[6]
            if args[0] == 'cp' and args[1] == container_id + ':/etc/apk/keys' and args[2] == '-':
                return copy_keyring(b'unexpected key' if bad_key else self.signing_key, extra=extra_key)
            if args == ['rm', container_id]:
                return container_id.encode()
            raise AssertionError(args)
        return image_id, diff_ids, container_id, commands, fake

    def test_copy_exact_file(self):
        self.assertEqual(copied_file(copy_tar('installed', b'abc'), 'installed', 100), b'abc')

    def test_copy_wrong_name(self):
        with self.assertRaises(ValueError):
            copied_file(copy_tar('other', b'abc'), 'installed', 100)

    def test_exact_keyring_copy_rejects_extra_or_link(self):
        self.assertEqual(copied_runtime_keyring(copy_keyring(self.signing_key)), self.signing_key)
        for kwargs in ({'extra': True}, {'symlink': True}):
            with self.assertRaises(ValueError):
                copied_runtime_keyring(copy_keyring(self.signing_key, **kwargs))

    def test_created_container_not_started(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate()
        result = verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(result['package_count'], 29)
        self.assertFalse(result['container_started'])
        self.assertEqual(result['runtime_repositories_sha256'], hashlib.sha256(self.repository).hexdigest())
        self.assertEqual(result['runtime_signing_key_sha256'], hashlib.sha256(self.signing_key).hexdigest())
        self.assertEqual(commands[-1], ['rm', container_id])
        self.assertFalse(any(cmd[0] in ('start', 'run', 'exec') for cmd in commands))

    def test_wrong_runtime_repository_or_key_fails_and_cleans(self):
        for case in ({'bad_repository': True}, {'bad_key': True}, {'extra_key': True}):
            image_id, diff_ids, container_id, commands, fake = self.simulate(**case)
            with self.assertRaises(ValueError):
                verify_loaded_web_database(image_id, diff_ids, run=fake)
            self.assertEqual(commands[-1], ['rm', container_id])

    def test_probe_same_image_materials_and_wrong_binary_cleanup(self):
        probe = self.probe
        evidence = scope.verify_probe_materials(*probe[2:])
        self.assertEqual(evidence['web_health_probe_original_notice_count'], 11)
        self.assertEqual(evidence['web_health_probe_go_version'], scope.PROBE_GO_VERSION)
        image_id, diff_ids, container_id, commands, fake = self.simulate(bad_probe=True)
        with self.assertRaises(ValueError):
            verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(commands[-1], ['rm', container_id])

    def test_probe_strict_metadata_and_elf_and_notice_negative(self):
        probe = self.probe
        with self.assertRaises(ValueError):
            scope.verify_probe_static_elf(b'not ELF')
        dynamic = bytearray(probe[2])
        struct.pack_into('<I', dynamic, 64, 3)
        with self.assertRaises(ValueError):
            scope.verify_probe_static_elf(bytes(dynamic))
        for wrong in (b'wrong', probe[4] + b'\tdep\tother\n',
                      probe[4].replace(b'CGO_ENABLED=0', b'CGO_ENABLED=1')):
            with self.assertRaises(ValueError):
                scope.verify_probe_buildinfo(wrong)
        for wrong in (b'command-line-arguments false\n', probe[5] + b'unknown false\n'):
            with self.assertRaises(ValueError):
                scope.verify_probe_stdlib(wrong)
        with self.assertRaises(ValueError):
            scope.verify_probe_notices(copy_tar('unexpected', b'x'), probe[1])

    def test_missing_package_fails_and_cleans(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate(modify=True)
        with self.assertRaises(ValueError):
            verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(commands[-1], ['rm', container_id])

    def test_ambiguous_create_only_removes_exact_owned_container(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate(bad_ack=True)
        with self.assertRaises(ValueError):
            verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(commands[-1], ['rm', container_id])

    def test_wrong_owner_does_not_remove_an_unverified_container(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate(bad_owner=True)
        with self.assertRaises(ValueError):
            verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertFalse(any(cmd[0] == 'rm' for cmd in commands))

    def test_standard_raw_scope_is_bound_to_same_loaded_image(self):
        for kind in ('valid','missing','raw','wrong-image','wrong-diff','bad-secret','missing-go','wrong-go','extra-go'):
            image_id, diff_ids, container_id, commands, fake = self.simulate()
            report={'SchemaVersion':2,'ArtifactType':'container_image','Trivy':{'Version':'0.75.0'},
                    'ReportID':'synthetic-test','Metadata':{'ImageID':image_id,'DiffIDs':diff_ids,
                    'ImageConfig':{'os':'linux','architecture':'amd64'},'OS':{'Family':'wolfi'}},
                    'Results':[{'Target':'synthetic','Class':'os-pkgs','Type':'wolfi',
                    'Packages':[{'Name':name,'Version':row['V']} for name,row in exact_lock().items()]}]}
            report['Results'].append(synthetic_go_scan())
            if kind=='missing-go':
                report['Results'].pop()
            if kind=='wrong-go':
                report['Results'][1]['Packages'][0]['Version']='v0.invalid'
            if kind=='extra-go':
                report['Results'].append(synthetic_go_scan())
            if kind=='missing':
                report['Results'][0]['Packages'].pop()
            if kind=='raw':
                report['Results'][0]['Vulnerabilities']=[{'synthetic':True}]
            if kind=='wrong-image':
                report['Metadata']['ImageID']='sha256:'+'d'*64
            if kind=='wrong-diff':
                report['Metadata']['DiffIDs']=[]
            if kind=='bad-secret':
                report['Results'][0]['Secrets']=[{'Severity':'LOW'}]
            if kind=='valid':
                result=verify_standard_web_scope(json.dumps(report).encode(),'deepresearch-scan-web:ci',run=fake)
                self.assertEqual(result['scanner_package_count'],29)
                self.assertEqual(result['package_count'],29)
                self.assertEqual(result['raw_findings'],0)
                self.assertTrue(result['passed'])
            else:
                with self.assertRaises(ValueError):
                    verify_standard_web_scope(json.dumps(report).encode(),'deepresearch-scan-web:ci',run=fake)
                self.assertFalse(any(cmd[0]=='create' for cmd in commands))

    def test_unexpected_mount_fails_and_cleans(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate(mounts=True)
        with self.assertRaises(ValueError):
            verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(commands[-1], ['rm', container_id])


if __name__ == '__main__':
    unittest.main()
