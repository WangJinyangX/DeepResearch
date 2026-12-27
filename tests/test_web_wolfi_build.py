"""Lightweight tests of the Web's exact package and OCI evidence contracts."""
from __future__ import annotations

import copy
import gzip
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import yaml

from frontend.docker import wolfi_build as web


def packed_file(name, payload):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        member = tarfile.TarInfo(name)
        member.size = len(payload)
        archive.addfile(member, io.BytesIO(payload))
    return gzip.compress(stream.getvalue(), mtime=0)


def installed(lock):
    return ('\n\n'.join('\n'.join(k + ':' + row[k] for k in web.INSTALLED_FIELDS)
                         for row in lock.values()) + '\n\n').encode()


def scan(lock):
    return {'Metadata': {'OS': {'Family': 'wolfi'}}, 'Results': [
        {'Class': 'os-pkgs', 'Type': 'wolfi',
         'Packages': [{'Name': p, 'Version': item['V'].rsplit('-', 1)[0],
                       'Release': item['V'].rsplit('-', 1)[1]}
                      for p, item in lock.items()]}
    ]}


class WebWolfiInputs(unittest.TestCase):
    def test_snapshot_is_complete_or_fails_without_network_fallback(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(web, 'INPUTS', Path(folder)), patch.object(web, 'urlopen') as request:
            self.assertFalse(web.using_snapshot())
            (Path(folder) / 'a.apk').write_bytes(b'locked')
            url = web.BASE + '/x86_64/a.apk'
            self.assertEqual(web.obtain(url, 6, 6, hashlib.sha256(b'locked').hexdigest()), b'locked')
            for source, limit, sha in [(url, 5, None), (url, 6, '0' * 64), (url + '.missing', 6, None)]:
                with self.assertRaises(ValueError):
                    web.obtain(source, limit, expected_sha=sha)
            request.assert_not_called()

    @patch.object(web, 'using_snapshot', return_value=False)
    @patch.object(web, 'urlopen')
    def test_connection_reset_reopens_only_the_same_fixed_input(self, request, snapshot):
        url = web.BASE + '/x86_64/a.apk'
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = url
        response.status = 200
        response.headers = {'Content-Length': '6'}
        response.read.side_effect = [ConnectionResetError(), b'locked']
        request.side_effect = [URLError(ConnectionResetError()), response, response]
        with patch('time.sleep') as sleep:
            self.assertEqual(web.obtain(url, 6, 6, web.digest(b'locked')), b'locked')
        self.assertEqual([call.args[0].full_url for call in request.call_args_list], [url] * 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(response.__exit__.call_count, 2)
        snapshot.assert_called_once()

    @patch.object(web, 'using_snapshot', return_value=False)
    @patch('time.sleep')
    def test_transport_retries_are_bounded_and_never_mask_validation(self, sleep, snapshot):
        url = web.BASE + '/x86_64/a.apk'
        for exc, calls in ((URLError(ConnectionResetError()), 3),
                           (URLError('invalid certificate'), 1), (HTTPError(url, 404, 'missing', {}, None), 1)):
            with self.subTest(error=exc), patch.object(web, 'urlopen', side_effect=exc) as request:
                with self.assertRaises(URLError) as raised:
                    web.obtain(url, 6)
                self.assertIs(raised.exception, exc)
                self.assertEqual(request.call_count, calls)
        with patch.object(web, 'urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.geturl.return_value = url
            response.status = 200
            response.headers = {}
            response.read.return_value = b'newest'
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                web.obtain(url, 6, 6, web.digest(b'locked'))
            request.assert_called_once()
        self.assertEqual(sleep.call_count, 2)

    def setUp(self):
        self.lock = web.exact_lock()

    def test_required_busybox_find_and_original_applets_contract(self):
        executable = '/usr/bin/busybox'
        applets = {'sh', 'cat', 'sha256sum', 'mktemp', 'rm', 'chmod', 'mv', 'ln', 'find', 'id'}
        for failure in (None, 'missing-find', 'missing-original', 'unexpected-busybox-wget', 'wrong-print0', 'unexpected-special'):
            commands = []

            def actual(*args):
                commands.append(args)
                if args == (executable, '--list'):
                    present = applets - ({'find'} if failure == 'missing-find' else
                                         {'cat'} if failure == 'missing-original' else set())
                    if failure == 'unexpected-busybox-wget':
                        present.add('wget')
                    return ('\n'.join(sorted(present)) + '\n').encode()
                if args == (executable, 'find', executable, '-type', 'f', '-print0'):
                    return b'wrong' if failure == 'wrong-print0' else (executable + '\0').encode()
                self.assertEqual(args, (executable, 'find', executable, '!', '-type', 'f', '!', '-type',
                                        'd', '-print0'))
                return b'unexpected\0' if failure == 'unexpected-special' else b''

            if failure is None:
                web.verify_required_busybox(actual)
                self.assertEqual(len(commands), 3)
            else:
                with self.assertRaises(ValueError):
                    web.verify_required_busybox(actual)

    def test_nginx_runtime_logs_are_direct_streams_without_dangling_apko_mutations(self):
        root = Path(__file__).resolve().parents[1] / 'frontend/docker'
        config = (root / 'nginx-main.conf').read_text(encoding='utf-8')
        self.assertIn('error_log stderr notice;', config)
        self.assertIn('access_log /dev/stdout combined;', config)
        self.assertNotIn('/var/log/nginx/access.log', config)
        self.assertNotIn('/var/log/nginx/error.log', config)
        paths = {row['path']: row for row in yaml.safe_load((root / 'wolfi.apko.yaml').read_bytes())['paths']}
        self.assertNotIn('/var/log/nginx/access.log', paths)
        self.assertNotIn('/var/log/nginx/error.log', paths)
        self.assertEqual(paths['/var/log/nginx']['type'], 'directory')
        self.assertEqual(paths['/var/cache/nginx']['uid'], 65532)
        self.assertEqual(paths['/var/cache/nginx']['gid'], 65532)

    def test_runtime_repository_is_distinct_from_offline_build_inputs(self):
        root = Path(__file__).resolve().parents[1] / 'frontend'
        contents = yaml.safe_load((root / 'docker/wolfi.apko.yaml').read_bytes())['contents']
        self.assertEqual(contents['runtime_repositories'], [web.BASE])
        self.assertEqual(contents['build_repositories'], ['/work/wolfi-snapshot'])
        self.assertNotIn('repositories', contents)
        dockerfile = (root / 'Dockerfile').read_text(encoding='utf-8')
        self.assertIn('RUN --network=none apko=', dockerfile)
        self.assertIn('--vcs=false --offline', dockerfile)

    def test_runtime_repository_actual_official_identity_required(self):
        key = b'synthetic repository-signing key bytes'
        with patch.object(web, 'KEY_SHA', hashlib.sha256(key).hexdigest()):
            valid = (web.BASE + '\n').encode()
            expected = web.verify_runtime_repository(valid, key)
            self.assertEqual(expected['runtime_repositories_sha256'], hashlib.sha256(valid).hexdigest())
            self.assertEqual(expected['runtime_signing_key_sha256'], hashlib.sha256(key).hexdigest())
            for repository in (b'', b'/work/wolfi-snapshot\n', valid + b'extra.invalid\n',
                               b'https://unapproved.invalid/os\n', valid.rstrip(b'\n'),
                               valid.replace(b'\n', b'\r\n')):
                with self.assertRaises(ValueError):
                    web.verify_runtime_repository(repository, key)
            with self.assertRaises(ValueError):
                web.verify_runtime_repository(valid, b'wrong key bytes')

    def test_exact_runtime_keyring_contains_only_the_fixed_regular_key(self):
        root = b'/etc/apk/keys'
        key = root + b'/' + web.KEY_NAME.encode()
        all_paths = root + b'\0' + key + b'\0'
        web.verify_runtime_keyring_paths(all_paths, key + b'\0')
        for paths, files in ((all_paths + root + b'/extra\0', key + b'\0'),
                             (all_paths, b''), (all_paths, key + b'\0' + key + b'\0'),
                             (all_paths[:-1], key + b'\0')):
            with self.assertRaises(ValueError):
                web.verify_runtime_keyring_paths(paths, files)

    def test_actual_official_apko_signature_receipt(self):
        self.assertEqual(web.verify_apko_receipt(), web.APKO_RECEIPT_SHA)
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'receipt.json'
            for raw in (b'{}', web.APKO_RECEIPT.read_bytes() + b'changed'):
                p.write_bytes(raw)
                with self.assertRaises(ValueError):
                    web.verify_apko_receipt(p)

    def test_exact_executable_bytes_from_authenticated_archive_before_execution(self):
        binary = b'ordinary synthetic tool bytes; not executable here'
        source = packed_file('apko_1.5.26_linux_amd64/apko', binary)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / web.APKO_SOURCE_ARCHIVE).write_bytes(source)
            executable = root / 'apko'
            executable.write_bytes(binary)
            with patch.object(web, 'APKO_SIZE', len(source)), patch.object(web, 'APKO_SHA', web.digest(source)), \
                 patch.object(web, 'verify_apko_receipt', return_value='test-receipt'):
                self.assertEqual(web.verify_apko_executable(root)['apko_binary_sha256'], web.digest(binary))
                executable.write_bytes(binary[:-1] + b'!')
                with self.assertRaises(ValueError):
                    web.verify_apko_executable(root)
                executable.write_bytes(binary)
                (root / web.APKO_SOURCE_ARCHIVE).write_bytes(source[:-1] + b'!')
                with self.assertRaises(ValueError):
                    web.verify_apko_executable(root)

    def test_exact_complete_lock(self):
        self.assertEqual(len(self.lock), 29)
        self.assertEqual(sum(int(x['S']) for x in self.lock.values()), 9598671)
        self.assertTrue(all(web.SHA256.fullmatch(x['apk_sha256']) for x in self.lock.values()))

    def test_installed_database_exact(self):
        self.assertEqual(set(web.verify_installed(installed(self.lock), self.lock)), set(self.lock))

    def test_database_rejects_missing(self):
        subset = self.lock.copy()
        subset.pop(next(iter(subset)))
        with self.assertRaises(ValueError):
            web.verify_installed(installed(subset), self.lock)

    def test_database_rejects_identity_difference(self):
        changed = copy.deepcopy(self.lock)
        changed[next(iter(changed))]['C'] = 'Q1wrong'
        with self.assertRaises(ValueError):
            web.verify_installed(installed(changed), self.lock)

    def test_database_rejects_duplicate(self):
        with self.assertRaises(ValueError):
            web.verify_installed(installed(self.lock) + installed(self.lock), self.lock)

    def test_scan_exact_29(self):
        self.assertEqual(set(web.verify_package_scan(scan(self.lock), self.lock)), set(self.lock))

    def test_scan_missing_os(self):
        wrong = scan(self.lock)
        wrong['Metadata']['OS']['Family'] = 'alpine'
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_scan_missing_package(self):
        wrong = scan(self.lock)
        wrong['Results'][0]['Packages'].pop()
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_scan_extra_package(self):
        wrong = scan(self.lock)
        wrong['Results'][0]['Packages'].append({'Name': 'extra', 'Version': '1-r0'})
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_scan_wrong_version(self):
        wrong = scan(self.lock)
        wrong['Results'][0]['Packages'][0]['Release'] = 'r999'
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_scan_missing_result(self):
        wrong = scan(self.lock)
        wrong['Results'].clear()
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_scan_duplicate_result(self):
        wrong = scan(self.lock)
        wrong['Results'].append(copy.deepcopy(wrong['Results'][0]))
        with self.assertRaises(ValueError):
            web.verify_package_scan(wrong, self.lock)

    def test_gzip_member_boundaries(self):
        a, b = packed_file('one', b'abc'), packed_file('two', b'def')
        parts = web.gzip_members(a + b, 2, 1024 * 1024)
        self.assertEqual(parts[0][0], a)
        self.assertEqual(web.get_tar_file(parts[1][1], 'two'), b'def')

    def test_gzip_rejects_missing_member(self):
        a = packed_file('one', b'abc')
        with self.assertRaises(ValueError):
            web.gzip_members(a, 2, 1024 * 1024)

    def test_gzip_rejects_truncated_member(self):
        a = packed_file('one', b'abc')
        with self.assertRaises((ValueError, EOFError)):
            web.gzip_members(a[:-7], 1, 1024 * 1024)

    def test_apk_wrong_full_bytes_rejected_before_parse(self):
        row = next(iter(self.lock.values()))
        with self.assertRaises(ValueError):
            web.verify_apk(b'wrong', Path('unused'), row)

    def test_oci_descriptor_identity(self):
        data = b'artifact'
        h = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blob = root / 'blobs' / 'sha256' / h
            blob.parent.mkdir(parents=True)
            blob.write_bytes(data)
            self.assertEqual(web.descriptor(root, {'digest': 'sha256:' + h, 'size': len(data)}), blob)
            blob.write_bytes(b'changed!')
            with self.assertRaises(ValueError):
                web.descriptor(root, {'digest': 'sha256:' + h, 'size': len(data)})

    def test_regular_rootfs_member(self):
        data = packed_file('usr/share/example', b'real')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'rootfs'
            with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
                web.safe_rootfs(archive, out)
            self.assertEqual((out / 'usr/share/example').read_bytes(), b'real')

    def test_apko_runtime_device_templates_are_never_materialized(self):
        def tar_devices():
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode='w') as archive:
                directory = tarfile.TarInfo('dev')
                directory.type = tarfile.DIRTYPE
                directory.mode = 0o755
                archive.addfile(directory)
                for path, (mode, major, minor) in web.APKO_RUNTIME_DEVICE_TEMPLATES.items():
                    member = tarfile.TarInfo(path.as_posix())
                    member.type = tarfile.CHRTYPE
                    member.mode, member.devmajor, member.devminor = mode, major, minor
                    archive.addfile(member)
                regular = tarfile.TarInfo('ordinary')
                regular.size = 3
                archive.addfile(regular, io.BytesIO(b'abc'))
            return buffer.getvalue()
        source = tar_devices()
        with tempfile.TemporaryDirectory() as tmp:
            default = Path(tmp) / 'default-rejected'
            with tarfile.open(fileobj=io.BytesIO(source), mode='r:') as archive:
                with self.assertRaisesRegex(ValueError, 'Unexpected non-file OCI member'):
                    web.safe_rootfs(archive, default)
            self.assertFalse(default.exists())
            actual = Path(tmp) / 'only-regular-files'
            with tarfile.open(fileobj=io.BytesIO(source), mode='r:') as archive:
                omitted = web.safe_rootfs(archive, actual, apko_runtime_device_templates=True)
            self.assertEqual(omitted, sorted(p.as_posix() for p in web.APKO_RUNTIME_DEVICE_TEMPLATES))
            self.assertTrue((actual / 'dev').is_dir())
            self.assertEqual(list((actual / 'dev').iterdir()), [])
            self.assertEqual((actual / 'ordinary').read_bytes(), b'abc')
            for field, value in (
                ('type', tarfile.FIFOTYPE), ('uid', 1), ('gid', 1),
                ('size', 1), ('mode', 0o777), ('devmajor', 2), ('devminor', 98),
                ('linkname', 'other'), ('name', 'dev//console'),
                ('name', 'dev/unreviewed'), ('name', 'dev/../console'),
            ):
                with self.subTest(field=field, value=value):
                    out = Path(tmp) / 'rejected'
                    with tarfile.open(fileobj=io.BytesIO(source), mode='r:') as archive:
                        member = next(item for item in archive.getmembers() if item.name == 'dev/console')
                        setattr(member, field, value)
                        with self.assertRaises(ValueError):
                            web.safe_rootfs(archive, out, apko_runtime_device_templates=True)
                    self.assertFalse(out.exists())
            with tarfile.open(fileobj=io.BytesIO(source), mode='r:') as archive:
                archive.getmembers().remove(next(item for item in archive.getmembers() if item.name == 'dev/null'))
                with self.assertRaises(ValueError):
                    web.safe_rootfs(archive, Path(tmp)/'missing-template', apko_runtime_device_templates=True)
            self.assertFalse((Path(tmp)/'missing-template').exists())

    def test_rootfs_duplicate_detection(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as archive:
            for _ in range(2):
                archive.addfile(tarfile.TarInfo('same'))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'rootfs'
            with tarfile.open(fileobj=io.BytesIO(data.getvalue()), mode='r:') as archive:
                with self.assertRaises(ValueError):
                    web.safe_rootfs(archive, out)
            self.assertFalse(out.exists())

    def test_oci_metadata_requires_fidelity(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as archive:
            member = tarfile.TarInfo('file')
            member.pax_headers = {'SCHILY.xattr.user.test': 'attribute'}
            archive.addfile(member)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'rootfs'
            with tarfile.open(fileobj=io.BytesIO(data.getvalue()), mode='r:') as archive:
                with self.assertRaises(ValueError):
                    web.safe_rootfs(archive, out)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
