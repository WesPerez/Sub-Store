"""Consume the same exact production-branch build as the original updater."""
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, '/usr/local/lib/sub-store-auto-update/current')
from adapters import probe, recovery_capacity, snapshot_directories
from common import CONFIG, DIGEST, Deferred, Rejected, locks, read, run, switch, unpack_zip, write_json
from sources import Source
from watch import load_config, status

ROOT = Path('/opt/sub-store')
STATE = Path('/var/lib/sub-store-auto-update/sub-store')
PENDING = STATE / 'native-pending.json'


def update():
    app = load_config(CONFIG)['application']
    check = {**app, 'kind': 'systemd', 'units': ['sub-store.service']}
    with locks([STATE / 'poll.lock', *app['locks']]):
        if PENDING.exists():
            pending = read(PENDING)
            previous = ROOT / 'releases' / pending['previous']
            run(['systemctl', 'stop', 'sub-store.service'])
            switch(ROOT, 'current', previous)
            run(['systemctl', 'start', 'sub-store.service'])
            probe(check, attempts=15)
            write_json(STATE / 'native-failed.json', pending)
            PENDING.unlink()
        current = (ROOT / 'current').resolve()
        if not app['enabled']:
            return status(STATE, app, 'disabled')
        source = Source(app, STATE)
        head = source.sync()
        probe(check)
        if head == current.name:
            return status(STATE, app, 'current', deployed_sha=head)
        candidate = source.candidate(current.name)
        if not candidate or candidate['head_sha'] != head:
            raise Deferred('Waiting for the exact branch head')
        if read(STATE / 'native-failed.json', {}).get('candidate') == head:
            raise Rejected('Candidate previously failed native acceptance')
        verified = source.verified(candidate)
        with tempfile.TemporaryDirectory(dir=ROOT / 'releases') as work:
            work = Path(work)
            archive = work / 'delivery.zip'
            asset = source.artifact(verified, archive, name='native-runtime')
            staged = work / 'runtime'
            if unpack_zip(archive, staged) != {'runtime.squashfs', 'image.json', 'SHA256SUMS'}:
                raise Rejected('Unexpected native delivery contents')
            manifest = read(staged / 'image.json')
            image, sep, digest = manifest['image'].partition('@')
            if manifest['revision'] != head or image != app['image'] or not sep or not DIGEST.fullmatch(digest):
                raise Rejected('Native runtime identity differs from the verified build')
            run(['sha256sum', '-c', 'SHA256SUMS'], cwd=staged)
            release = ROOT / 'releases' / head
            if release.exists():
                if (release / 'SHA256SUMS').read_bytes() != (staged / 'SHA256SUMS').read_bytes():
                    raise Rejected('Immutable release already exists with a different digest')
                run(['sha256sum', '-c', 'SHA256SUMS'], cwd=release)
            else:
                staged.rename(release)
            if source.sync() != head:
                raise Deferred('Branch advanced during preparation')
            recovery_capacity(app, STATE, include_code=False)
            recovery = Path(tempfile.mkdtemp(prefix='native-recovery-', dir=STATE))
            write_json(PENDING, {'candidate': head, 'previous': current.name, 'recovery': str(recovery)})
            try:
                run(['systemctl', 'stop', 'sub-store.service'])
                write_json(recovery / 'manifest.json', snapshot_directories(app, recovery / 'data'))
                switch(ROOT, 'current', release)
                run(['systemctl', 'start', 'sub-store.service'])
                probe(check, attempts=20)
            except BaseException:
                run(['systemctl', 'stop', 'sub-store.service'])
                switch(ROOT, 'current', current)
                run(['systemctl', 'start', 'sub-store.service'])
                probe(check, attempts=15)
                write_json(STATE / 'native-failed.json', read(PENDING))
                PENDING.unlink()
                raise
            previous = read(STATE / 'native-deployed.json', {})
            write_json(STATE / 'native-deployed.json', {'source_sha': head, 'asset_sha256': asset,
                       'build': candidate['id'], 'recovery': str(recovery), 'previous': current.name})
            PENDING.unlink()
            old = Path(previous.get('recovery', '/'))
            if old.parent == STATE and old.name.startswith('native-recovery-') and old != recovery:
                shutil.rmtree(old)
            return status(STATE, app, 'current', deployed_sha=head)


if __name__ == '__main__':
    try:
        update()
    except Deferred as error:
        print(json.dumps({'state': 'waiting', 'reason': str(error)}))
