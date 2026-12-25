import io
import json
import tarfile
import unittest

from frontend.docker.wolfi_build import exact_lock, INSTALLED_FIELDS
from scripts.check_web_wolfi_scope import (AUDIT_LABEL, copied_file, verify_loaded_web_database, verify_standard_web_scope)


def copy_tar(name, content):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as archive:
        entry = tarfile.TarInfo(name)
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))
    return buf.getvalue()


class ActualWebContract(unittest.TestCase):
    def simulate(self, modify=False, mounts=False, bad_owner=False, bad_ack=False):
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
                return copy_tar('os-release', b'ID=wolfi\n')
            if args == ['rm', container_id]:
                return container_id.encode()
            raise AssertionError(args)
        return image_id, diff_ids, container_id, commands, fake

    def test_copy_exact_file(self):
        self.assertEqual(copied_file(copy_tar('installed', b'abc'), 'installed', 100), b'abc')

    def test_copy_wrong_name(self):
        with self.assertRaises(ValueError):
            copied_file(copy_tar('other', b'abc'), 'installed', 100)

    def test_created_container_not_started(self):
        image_id, diff_ids, container_id, commands, fake = self.simulate()
        result = verify_loaded_web_database(image_id, diff_ids, run=fake)
        self.assertEqual(result['package_count'], 29)
        self.assertFalse(result['container_started'])
        self.assertEqual(commands[-1], ['rm', container_id])
        self.assertFalse(any(cmd[0] in ('start', 'run', 'exec') for cmd in commands))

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
        for kind in ('valid','missing','raw','wrong-image','wrong-diff','bad-secret'):
            image_id, diff_ids, container_id, commands, fake = self.simulate()
            report={'SchemaVersion':2,'ArtifactType':'container_image','Trivy':{'Version':'0.75.0'},
                    'ReportID':'synthetic-test','Metadata':{'ImageID':image_id,'DiffIDs':diff_ids,
                    'ImageConfig':{'os':'linux','architecture':'amd64'},'OS':{'Family':'wolfi'}},
                    'Results':[{'Target':'synthetic','Class':'os-pkgs','Type':'wolfi',
                    'Packages':[{'Name':name,'Version':row['V']} for name,row in exact_lock().items()]}]}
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
