"""Check the Wolfi runtime and image inventory contracts."""
from __future__ import annotations

import base64
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import check_backend_wolfi_runtime as gate

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'backend_wolfi_build_pure_test_module', ROOT / 'business-backend/runtime/wolfi_backend_build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def packed(name, content):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w') as archive:
        member = tarfile.TarInfo(name)
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return gzip.compress(out.getvalue(), mtime=0)


class BackendWolfiContracts(unittest.TestCase):
    def test_exact_actual_frozen_inputs_and_jre_bytes_profile(self):
        lock = build.exact_backend_lock()
        profile, gate_lock, manifest = gate.exact_profile()
        self.assertEqual(gate_lock, lock)
        self.assertEqual(len(lock), 35)
        self.assertEqual(sum(int(row['S']) for row in lock.values()), 76598558)
        self.assertEqual(len(manifest['entries']), 249)
        self.assertEqual(manifest['entries']['bin/java']['type'], 'file')
        self.assertEqual(manifest['entries']['lib/security/cacerts']['target'], '/etc/ssl/certs/java/cacerts')
        self.assertEqual(profile['schema'], 'deepresearch-backend-wolfi-runtime-v1')
        self.assertEqual(profile['verified_native_identity_sha256'],
                         '95dff1f7abff68fd01e88d3e12b552c47506afb6e95a11d21f275be17beecc97')
        self.assertEqual(set(build.SOURCE_PATHS), gate.SOURCE_PATHS)

    def test_exact_original_apko_receipt_at_both_build_paths(self):
        dockerfile = (ROOT / 'business-backend/Dockerfile').read_text(encoding='utf-8')
        self.assertIn('COPY frontend/docker/wolfi_build.py frontend/docker/apko-source-tool-signature.json '
                      'frontend/docker/\n', dockerfile)
        self.assertIn('COPY frontend/docker/apko-source-tool-signature.json '
                      '/work/apko-source-tool-signature.json\n', dockerfile)
        original = (ROOT / 'frontend/docker/apko-source-tool-signature.json').read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), build.common.APKO_RECEIPT_SHA)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / 'frontend/docker/apko-source-tool-signature.json'
            nested.parent.mkdir(parents=True)
            expected = root / 'apko-source-tool-signature.json'
            for path in (nested, expected):
                with self.assertRaises(ValueError):
                    build.common.verify_apko_receipt(path)
                path.write_bytes(original + b' ')
                with self.assertRaises(ValueError):
                    build.common.verify_apko_receipt(path)
                path.write_bytes(original)
                self.assertEqual(build.common.verify_apko_receipt(path), build.common.APKO_RECEIPT_SHA)
            self.assertEqual(nested.read_bytes(), expected.read_bytes())

    def test_bounded_diagnostic_never_returns_unreviewed_error_or_path(self):
        info = {}
        gate.diagnostic_mark(info, 'raw-java')
        info['raw_actual_Java_package_count'] = 142
        info['raw_actual_OS_package_count'] = 35
        expected = gate.bounded_failure_diagnostic(
            ValueError('Backend raw Java package coverage differs from unchanged application baseline'), info)
        self.assertEqual(expected, {'failed_stage': 'raw-java', 'failure_category': 'raw-java-inventory',
                                    'raw_actual_Java_package_count': 142, 'raw_actual_OS_package_count': 35})
        unknown = gate.bounded_failure_diagnostic(ValueError('synthetic arbitrary message'), {'stage': 'x'})
        self.assertEqual(unknown, {'failed_stage': 'unknown', 'failure_category': 'other-ordinary-validation-error'})
        with self.assertRaises(ValueError):
            gate.diagnostic_mark(info, 'arbitrary')
        self.assertEqual(gate.bounded_failure_diagnostic(ValueError('synthetic arbitrary message'),
                         {'stage': 'jre', 'raw_actual_Java_package_count': 100001}),
                         {'failed_stage': 'jre', 'failure_category': 'other-ordinary-validation-error'})

    def test_candidate_identity_copier_specific_paths_and_regular_bytes(self):
        container = 'a' * 64
        raw = b'ordinary candidate file bytes'

        def archived(basename, kind='file'):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w') as archive:
                member = tarfile.TarInfo(basename)
                if kind in ('symlink', 'hardlink', 'directory'):
                    member.type = {'symlink': tarfile.SYMTYPE, 'hardlink': tarfile.LNKTYPE,
                                   'directory': tarfile.DIRTYPE}[kind]
                    member.linkname = 'other' if kind != 'directory' else ''
                    archive.addfile(member)
                else:
                    member.size = len(raw)
                    archive.addfile(member, io.BytesIO(raw))
                if kind == 'multiple':
                    archive.addfile(tarfile.TarInfo('unexpected'))
            stream.seek(0)
            return stream

        class Process:
            def __init__(self, data):
                self.stdout = data
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def poll(self):
                return 0
            def wait(self, timeout):
                return 0

        self.assertEqual(set(gate.CANDIDATE_IDENTITY_FILES), {
            '/lib/apk/db/installed', '/etc/apk/repositories', '/app/backend-runtime-source-fingerprint.txt',
            '/etc/ssl/certs/java/cacerts', '/app/backend-base-identity.json'})
        for name, (limit, want_bytes) in gate.CANDIDATE_IDENTITY_FILES.items():
            self.assertGreater(limit, len(raw))
            with patch.object(gate.subprocess, 'Popen', return_value=Process(archived(Path(name).name))) as run:
                value = gate.candidate_identity_file(container, name)
                self.assertEqual(value, raw if want_bytes else hashlib.sha256(raw).hexdigest())
                self.assertEqual(run.call_args.args[0], ['docker', 'cp', container + ':' + name, '-'])
        for path in ('/app/app.jar', '/etc/other', '/lib/apk/db/../installed'):
            with patch.object(gate.subprocess, 'Popen') as run:
                with self.assertRaises(ValueError):
                    gate.candidate_identity_file(container, path)
                run.assert_not_called()
        for name, kind in (('installed', 'symlink'), ('installed', 'hardlink'), ('installed', 'directory'),
                           ('wrong', 'file'), ('installed', 'multiple')):
            with patch.object(gate.subprocess, 'Popen', return_value=Process(archived(name, kind))):
                with self.assertRaises(ValueError):
                    gate.candidate_identity_file(container, '/lib/apk/db/installed')

        with patch.object(gate.subprocess, 'Popen') as run:
            with self.assertRaises(ValueError):
                gate.candidate_identity_file('invalid', '/lib/apk/db/installed')
            run.assert_not_called()
        oversized = tarfile.TarInfo('repositories')
        oversized.size = gate.CANDIDATE_IDENTITY_FILES['/etc/apk/repositories'][0] + 1
        with patch.object(gate.subprocess, 'Popen', return_value=Process(io.BytesIO(oversized.tobuf()))):
            with self.assertRaises(ValueError):
                gate.candidate_identity_file(container, '/etc/apk/repositories')
        trailing = archived('installed').getvalue() + b'x' * (2 * 1024**2)
        with patch.object(gate.subprocess, 'Popen', return_value=Process(io.BytesIO(trailing))):
            with self.assertRaises(ValueError):
                gate.candidate_identity_file(container, '/lib/apk/db/installed')

        class ExitFailure(Process):
            def wait(self, timeout):
                return 1

        with patch.object(gate.subprocess, 'Popen', return_value=ExitFailure(archived('installed'))):
            with self.assertRaises(ValueError):
                gate.candidate_identity_file(container, '/lib/apk/db/installed')

        class TimedProcess(Process):
            killed = False
            def poll(self):
                return 0 if self.killed else None
            def kill(self):
                self.killed = True

        class ImmediateTimer:
            def __init__(self, seconds, callback):
                if seconds != 30:
                    raise AssertionError("incorrect bounded candidate copy timeout")
                self.callback = callback
            def start(self):
                self.callback()
            def cancel(self):
                pass

        proc = TimedProcess(archived('installed'))
        with patch.object(gate.subprocess, 'Popen', return_value=proc), patch.object(gate, 'Timer', ImmediateTimer):
            with self.assertRaises(ValueError):
                gate.candidate_identity_file(container, '/lib/apk/db/installed')
        self.assertTrue(proc.killed)

    def test_inventory_diagnostic_counts_and_fixed_metadata_only(self):
        info = {}
        gate.record_full_inventory_diagnostic({'artifacts': [
            {'type':'apk','name':'synthetic','version':'1'}, {'type':'binary','name':'x','version':'unknown'},
            {'type':'java-archive','name':'','version':''}, {'type':'unreviewed','name':'y','version':'(devel)'}]}, info)
        counts = info['actual_full_inventory_counts']
        self.assertEqual(counts['apk'], {'count':1,'unknown_name':0,'unknown_version':0})
        self.assertEqual(counts['binary']['unknown_version'], 1)
        self.assertEqual(counts['java-archive']['unknown_name'], 1)
        self.assertEqual(counts['other']['unknown_version'], 1)
        profile, _, _ = gate.exact_profile()
        gate.record_native_metadata_diagnostic({'artifacts':[{'foundBy':'invalid','type':'binary','version':'unknown'}]},
                                               profile, info)
        self.assertTrue(info['actual_native_metadata_booleans']['exactly_one_artifact'])
        self.assertFalse(info['actual_native_metadata_booleans']['known_version'])
        result = gate.bounded_failure_diagnostic(
            gate.native.NativeGateError('Full inventory package/version is unknown'), info)
        self.assertEqual(result['failure_category'], 'full-inventory-unknown-identity')
        self.assertNotIn('synthetic', str(result))
        self.assertNotIn('unreviewed', str(result))
        self.assertEqual(gate.bounded_failure_diagnostic(gate.native.NativeGateError(
            'Full JVM/image inventory coverage is below its reviewed package baseline'), info)['failure_category'],
            'full-inventory-below-minimum')

    def test_wrong_complete_lock_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lock.json'
            data = build.LOCK.read_bytes()
            path.write_bytes(data + b' ')
            with self.assertRaises(ValueError):
                build.exact_backend_lock(path)

    def test_actual_gzip_member_and_payload_contract_synthetic(self):
        payload = packed('usr/share/synthetic', b'ordinary synthetic package bytes')
        info = ('pkgname = synthetic\npkgver = 1-r0\narch = x86_64\norigin = synthetic\n'
                'license = MIT\ncommit = sample\nsize = 32\ndatahash = '
                + hashlib.sha256(payload).hexdigest() + '\n').encode()
        control = packed('.PKGINFO', info)
        data = control + payload
        row = {'P': 'synthetic', 'V': '1-r0', 'A': 'x86_64', 'o': 'synthetic',
               'L': 'MIT', 'c': 'sample', 'I': '32', 'S': str(len(data)),
               'C': 'Q1' + base64.b64encode(hashlib.sha1(control, usedforsecurity=False).digest()).decode(),
               'apk_sha256': hashlib.sha256(data).hexdigest()}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.apk'
            path.write_bytes(data)
            observed = build.verify_backend_apk(path, Path(tmp)/'unused', row)
            self.assertEqual(observed['payload_sha256'], hashlib.sha256(payload).hexdigest())
            for change in ({'C': 'Q1wrong'}, {'V': '2-r0'}, {'apk_sha256': 'f'*64}):
                with self.assertRaises(ValueError):
                    build.verify_backend_apk(path, Path(tmp)/'unused', {**row, **change})
            path.write_bytes(data[:-1])
            with self.assertRaises(ValueError):
                build.verify_backend_apk(path, Path(tmp)/'unused', row)

    def test_confined_path_uses_only_own_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'file').write_bytes(b'actual fixture')
            self.assertEqual(build.confined_path(root, '/file'), root/'file')
            with self.assertRaises(ValueError):
                build.confined_path(root, '/../outside')

    def test_jre_stream_exact_files_links_modes_and_rejects_extra(self):
        def tar(extra=False, wrong_mode=False):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w') as archive:
                n = tarfile.TarInfo('bin/java')
                n.mode = 0o644 if wrong_mode else 0o755
                n.size = 3
                archive.addfile(n, io.BytesIO(b'abc'))
                link = tarfile.TarInfo('cacerts')
                link.type = tarfile.SYMTYPE
                link.mode = 0o777
                link.linkname = '/etc/certs'
                archive.addfile(link)
                if extra:
                    archive.addfile(tarfile.TarInfo('unknown'))
            return io.BytesIO(stream.getvalue())

        expected = {'bin/java': {'type': 'file', 'mode': 0o755, 'bytes': 3,
                                 'sha256': hashlib.sha256(b'abc').hexdigest()},
                    'cacerts': {'type': 'symlink', 'mode': 0o777, 'target': '/etc/certs'}}
        self.assertEqual(gate.verify_jre_stream(tar(), expected)['verified_entries'], 2)
        for kwargs in ({'extra': True}, {'wrong_mode': True}):
            with self.assertRaises(ValueError):
                gate.verify_jre_stream(tar(**kwargs), expected)

    def test_native_observation_never_formal_approval(self):
        profile, _, _ = gate.exact_profile()
        release = {**profile['expected_actual_signed_release_identity'], 'semanticVersion': 'synthetic',
                   'sourceRepo': 'https://example.invalid/synthetic', 'imageType': 'JRE'}
        a = {'name': 'synthetic', 'version': '21.0.13.1', 'type': 'binary', 'foundBy': 'java-jvm-cataloger',
             'metadataType': 'java-jvm-installation', 'metadata': {'release': release},
             'cpes': [{'cpe': profile['expected_declared_openjdk_cpe'], 'source': 'declared'}],
             'locations': [{'path': profile['jre_release_file']}]}
        self.assertTrue(gate.native_observation({'artifacts': [a]}, profile)['identity_verified_separately'])
        for value in ([], [{**a, 'cpes': []}], [{**a, 'locations': []}]):
            with self.assertRaises(ValueError):
                gate.native_observation({'artifacts': value}, profile)

    def test_full_inventory_retains_owned_binary_and_original_relationships(self):
        actual_native = gate.scanner_config_bytes('native')
        self.assertEqual(actual_native, b'{"exclude":[],"check-for-app-update":false}\n')
        actual_full = json.loads(gate.scanner_config_bytes('full'))
        self.assertEqual(actual_full, {
            **json.loads(actual_native), 'package': {'exclude-binary-overlap-by-ownership': False},
            'relationships': {'package-file-ownership': True, 'package-file-ownership-overlap': True}})
        with self.assertRaises(ValueError):
            gate.scanner_config_bytes('unreviewed')

    def test_same_source_actual_observed_java_coverage_never_replaces_original_floor(self):
        profile, _, _ = gate.exact_profile()
        self.assertEqual(profile['original_minimum_inventory'], {'apk': 35, 'binary': 1, 'java-archive': 79})
        a = {'type': 'java-archive', 'name': 'synthetic', 'version': '1'}
        self.assertEqual(gate.require_current_full_java_coverage({'artifacts': [a] * 144}), 144)
        with self.assertRaises(ValueError):
            gate.require_current_full_java_coverage({'artifacts': [a] * 143})

    def test_full_cataloger_selection_is_additive(self):
        self.assertEqual(gate.scan_cataloger_selection('native'),
                         ['--override-default-catalogers', 'java-jvm-cataloger'])
        self.assertEqual(gate.scan_cataloger_selection('full'),
                         ['--select-catalogers', '+java-jvm-cataloger'])
        with self.assertRaises(ValueError):
            gate.scan_cataloger_selection('unreviewed')

    def test_actual_full_and_native_JVM_identity_match_without_merging_reports(self):
        profile, _, _ = gate.exact_profile()
        release = {**profile['expected_actual_signed_release_identity'], 'semanticVersion': 'synthetic',
                   'sourceRepo': 'https://example.invalid/synthetic', 'imageType': 'JRE'}
        a = {'name': 'synthetic', 'version': '21.0.13.1', 'type': 'binary', 'foundBy': 'java-jvm-cataloger',
             'metadataType': 'java-jvm-installation', 'metadata': {'release': release, 'files': ['/etc/ssl/certs/java/cacerts']},
             'cpes': [{'cpe': profile['expected_declared_openjdk_cpe'], 'source': 'declared'}],
             'locations': [{'path': profile['jre_release_file']}], 'purl': 'pkg:generic/synthetic'}
        native_identity = gate.actual_cataloged_jvm_identity({'artifacts': [a]}, profile)
        unrelated = {'name': 'other', 'version': '1', 'type': 'java-archive'}
        self.assertIsNone(gate.require_same_actual_cataloged_jvm({'artifacts': [unrelated, a]},
                                                               profile, native_identity))
        for full in ([], [unrelated], [a, a], [{**a, 'version':'different'}],
                     [{**a, 'locations': []}], [{**a, 'purl':'pkg:generic/other'}],
                     [{**a, 'metadata': {'release': release}}],
                     [{**a, 'metadata': {'release': release, 'files': ['/different/cacerts']}}],
                     [{**a, 'metadata': {**a['metadata'], 'release': {**release, 'semanticVersion':'different'}}}]):
            with self.assertRaises(ValueError):
                gate.require_same_actual_cataloged_jvm({'artifacts': full}, profile, native_identity)
        with self.assertRaises(ValueError):
            gate.require_same_actual_cataloged_jvm({'artifacts':[a]}, profile, None)

    def test_exact_full_scope_rejects_inventory_changes_and_shell(self):
        profile, lock, _ = gate.exact_profile()
        artifacts = []
        for n, pkg in lock.items():
            purl = f"pkg:apk/wolfi/{n}@{pkg['V']}?arch=x86_64&distro=wolfi-20230201"
            if pkg['o'] != n:
                purl += '&upstream=' + pkg['o']
            artifacts.append({'type': 'apk', 'name': n, 'version': pkg['V'], 'purl': purl,
                              'metadata': {'architecture': 'x86_64'}, 'metadataType': 'apk-db-entry',
                              'foundBy': 'apk-db-cataloger', 'locations': [{'path': '/usr/lib/apk/db/installed'}]})
        # Explicit split package fixture. One origin cannot satisfy a missing database entry.
        paths = ['/usr/lib/libbrotlicommon.so.1.2.1', '/usr/lib/libbrotlidec.so.1.2.1', '/usr/lib/libbrotlienc.so.1.2.1']
        profile['elf_files'] = {p: profile['elf_files'][p] for p in paths}
        elf = {'type': 'apk', 'name': 'brotli', 'version': '1.2.1-r4',
               'purl': 'pkg:apk/wolfi/brotli@1.2.1-r4?distro=wolfi', 'metadata': {'architecture': 'x86_64'},
               'metadataType': 'elf-binary-package-note-json-payload', 'foundBy': 'elf-binary-package-cataloger',
               'locations': [{'path': p} for p in reversed(paths)]}
        artifacts += [elf, {'type': 'binary', 'name': 'jvm', 'version': '21', 'foundBy': 'java-jvm-cataloger'}]
        artifacts += [{'type': 'java-archive', 'name': 'synthetic-' + str(i), 'version': '1'} for i in range(79)]
        files = [{'location': {'path': '/app/app.jar'}}]
        self.assertEqual(gate.full_scope({'artifacts': artifacts, 'files': files}, lock, profile)
                         ['actual_complete_APK_scope'], 35)
        with self.assertRaises((ValueError, gate.native.NativeGateError)):
            gate.full_scope({'artifacts': artifacts[1:], 'files': files}, lock, profile)
        with self.assertRaises(ValueError):
            gate.full_scope({'artifacts': artifacts, 'files': [{'location': {'path': '/bin/sh'}}]}, lock, profile)
        for extra in ([], [elf, elf], [artifacts[0]], [dict(elf, name='extra')], [dict(elf, version='1')],
                      [dict(elf, metadata={'architecture': 'other'})], [dict(elf, purl='other')],
                      [dict(elf, locations=elf['locations'][:2])], [dict(elf, foundBy='unrelated')],
                      [dict(elf, locations=elf['locations'] + [{'path': '/usr/bin/other'}])]):
            with self.assertRaises(ValueError):
                gate.full_scope({'artifacts': artifacts[:35] + extra + artifacts[36:], 'files': files}, lock, profile)

        for path, imports in [('/usr/lib/libssl.so.4', []), ('/app/app.jar', ['libcrypto.so.4'])]:
            with self.assertRaisesRegex(ValueError, 'Unexpected native TLS'):
                gate.full_scope({'artifacts': artifacts, 'files': [
                    {'location': {'path': path}, 'executable': {'importedLibraries': imports}}]}, lock, profile)

    def test_snapshot_still_requires_signed_apk_bytes(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(build, 'urlopen') as request:
            inputs = Path(folder) / 'inputs'
            inputs.mkdir()
            target = Path(folder) / 'package.apk'
            (inputs / target.name).write_bytes(b'wrong')
            row = {'S': '5', 'apk_sha256': hashlib.sha256(b'valid').hexdigest()}
            with patch.object(build.common, 'INPUTS', inputs):
                build.download_exact_apk(target, row)
                with self.assertRaisesRegex(ValueError, 'whole APK'):
                    build.verify_backend_apk(target, None, row)
                with self.assertRaisesRegex(ValueError, 'Missing'):
                    build.download_exact_apk(target.with_name('absent.apk'), row)
            request.assert_not_called()

    def test_engine_and_archive_reports_are_not_interchangeable(self):
        profile, lock, _ = gate.exact_profile()
        engine, config = 'sha256:' + '1' * 64, 'sha256:' + '2' * 64
        layers = ['layer-1', 'layer-2']
        inspection = {'Id': engine, 'RootFS': {'Layers': layers}}
        report = {'SchemaVersion': 2, 'ArtifactType': 'container_image', 'Trivy': {'Version': '0.75.0'},
                  'Metadata': {'OS': {'Family': 'wolfi'}, 'ImageConfig': {'os': 'linux', 'architecture': 'amd64'},
                               'DiffIDs': layers},
                  'Results': [{'Type': 'wolfi', 'Class': 'os-pkgs', 'Target': 'wolfi',
                               'Packages': [{'Name': k, 'Version': v['V']} for k, v in lock.items()]},
                              {'Type': 'jar', 'Target': 'app.jar', 'Class': 'lang-pkgs',
                               'Packages': [{'Name': str(i), 'Version': '1'} for i in range(142)]}]}
        for expected, wrong in ((engine, config), (config, engine)):
            report['Metadata'].update(ImageID=expected, DiffIDs=layers)
            self.assertEqual(gate.check_raw(report, inspection, lock, profile, report_id=expected)['raw_findings'], 0)
            with self.assertRaises(ValueError):
                gate.check_raw(report, inspection, lock, profile, report_id=wrong)
            report['Metadata']['DiffIDs'] = layers[::-1]
            with self.assertRaises(ValueError):
                gate.check_raw(report, inspection, lock, profile, report_id=expected)

    def test_ownership_and_file_hash_are_both_required(self):
        profile, _, manifest = gate.exact_profile()
        name = '/usr/lib/jvm/java-21-openjdk/bin/java'
        profile['elf_files'] = {name: profile['elf_files'][name]}
        db = b'P:openjdk-21-jre-headless\nF:usr/lib/jvm/java-21-openjdk/bin\nR:java\n'
        self.assertEqual(gate.verify_elf_files(None, db, profile, manifest), 1)
        for invalid in (b'', db + b'\n' + db, db.replace(b'openjdk', b'other', 1)):
            with self.assertRaises(ValueError):
                gate.verify_elf_files(None, invalid, profile, manifest)
        manifest['entries']['bin/java']['sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            gate.verify_elf_files(None, db, profile, manifest)


if __name__ == '__main__':
    unittest.main()
