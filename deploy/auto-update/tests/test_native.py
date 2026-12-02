import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native
from common import Deferred, Rejected, read


class NativeTransactionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / 'app'
        self.old = self.root / 'releases' / ('a' * 40)
        self.new = self.root / 'releases' / ('b' * 40)
        self.old.mkdir(parents=True)
        self.new.mkdir()
        self.current = self.root / 'current'
        self.current.symlink_to(self.old)
        self.state = base / 'state'
        self.state.mkdir()
        self.data = base / 'data'
        self.data.mkdir()
        self.settings = self.data / 'root.json'
        self.settings.write_text('original')
        self.app = {'id': 'sub-store', 'root': str(self.root), 'kind': 'systemd',
                    'data_directories': [str(self.data)]}
        boot_permission = patch.object(native, 'CANDIDATE_START', base / 'candidate-start')
        boot_permission.start()
        self.addCleanup(boot_permission.stop)
        self.calls = []

    def service(self, action, units):
        self.calls.append((action, self.current.resolve().name))

    def fail_acceptance(self, *, mutate=False):
        def probe(app, *, attempts):
            if self.current.resolve() == self.new:
                if mutate:
                    self.settings.write_text('new format')
                raise Deferred('synthetic acceptance failure')
        with patch.object(native, 'recovery_capacity'), patch.object(native, 'release_identity'), \
             patch.object(native, 'systemctl', side_effect=self.service), patch.object(native, 'probe', side_effect=probe):
            with self.assertRaises(Rejected):
                native.promote(self.app, self.state, self.root, self.old, self.new, {})

    def test_unchanged_data_can_restart_prior_release(self):
        self.fail_acceptance()
        self.assertEqual(self.current.resolve(), self.old)
        self.assertEqual(self.settings.read_text(), 'original')
        self.assertEqual(self.calls[-1], ('start', self.old.name))
        self.assertFalse((self.state / 'native-pending.json').exists())
        self.assertFalse((self.root / 'native-hold').exists())
        self.assertEqual(read(self.state / 'native-failed.json')['candidate'], self.new.name)

    def test_changed_data_holds_launch_and_preserves_verified_copy(self):
        self.fail_acceptance(mutate=True)
        pending = read(self.state / 'native-pending.json')
        self.assertEqual(pending['phase'], 'data_changed')
        self.assertEqual(self.current.resolve(), self.new)
        self.assertEqual(self.settings.read_text(), 'new format')
        self.assertEqual((Path(pending['recovery']) / 'data/0/root.json').read_text(), 'original')
        self.assertEqual(self.calls[-1], ('stop', self.new.name))
        self.assertTrue((self.root / 'native-hold').is_file())
        with patch.object(native, 'systemctl') as service:
            with self.assertRaises(Rejected):
                native.recover(self.app, self.state, self.root, pending)
        service.assert_not_called()

    def test_interrupted_accepted_release_finalizes_without_restart(self):
        def crash_once(app, state, root, pending):
            self.assertEqual(pending['phase'], 'accepted')
            raise RuntimeError('interrupted after acceptance')
        with patch.object(native, 'recovery_capacity'), patch.object(native, 'systemctl', side_effect=self.service), \
             patch.object(native, 'probe'), patch.object(native, 'recover', side_effect=crash_once):
            with self.assertRaises(RuntimeError):
                native.promote(self.app, self.state, self.root, self.old, self.new, {'build': 'verified-build'})
        pending = read(self.state / 'native-pending.json')
        with patch.object(native, 'systemctl') as service:
            native.recover(self.app, self.state, self.root, pending)
        service.assert_not_called()
        self.assertEqual(read(self.state / 'native-deployed.json')['source_sha'], self.new.name)
        self.assertFalse((self.state / 'native-pending.json').exists())

    def test_rejects_unlisted_or_wrong_checksum(self):
        from common import write_json
        app = {'image': 'ghcr.io/wesperez/sub-store'}
        image = app['image'] + '@sha256:' + 'b' * 64
        write_json(self.new / 'image.json', {'image': image, 'revision': self.new.name})
        (self.new / 'runtime.squashfs').write_bytes(b'synthetic')
        sums = self.new / 'SHA256SUMS'
        sums.write_text(''.join(f'{hashlib.sha256((self.new / name).read_bytes()).hexdigest()}  {name}\n'
                                for name in ('runtime.squashfs', 'image.json')))
        self.assertEqual(native.release_identity(self.new, app, self.new.name), image)
        sums.write_text(sums.read_text() + f'{"0" * 64}  /etc/passwd\n')
        with self.assertRaises(Rejected):
            native.release_identity(self.new, app, self.new.name)
