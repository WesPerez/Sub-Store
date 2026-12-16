#!/usr/bin/env python3
"""Update the native Sub-Store service from its exact hosted CI delivery."""
import argparse
import json
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

from adapters import probe, recovery_capacity, snapshot_directories, systemctl
from common import (CONFIG, DIGEST, PROJECT, SHA, STATE, Deferred, Rejected, digest, locks,
                    read, run, switch, sync, unpack_zip, write_json)
from sources import Source
import updater
from watch import load_config, status

UNITS = ['sub-store.service']
RELEASE_FILES = {'runtime.squashfs', 'image.json', 'SHA256SUMS'}
CANDIDATE_START = Path('/run/sub-store-candidate-start')


def release_identity(release, app, sha):
    if (release.is_symlink() or not release.is_dir() or {p.name for p in release.iterdir()} != RELEASE_FILES
            or any(p.is_symlink() or not p.is_file() for p in release.iterdir())):
        raise Rejected('Unexpected native runtime inventory')
    manifest = read(release / 'image.json')
    image, separator, image_digest = manifest['image'].partition('@')
    if manifest['revision'] != sha or image != app['image'] or not separator or not DIGEST.fullmatch(image_digest):
        raise Rejected('Native runtime identity differs from the verified build')
    sums = (release / 'SHA256SUMS').read_text().splitlines()
    expected = [re.fullmatch(r'[a-f0-9]{64}  (runtime\.squashfs|image\.json)', line) for line in sums]
    if len(expected) != 2 or any(item is None for item in expected) or {item[1] for item in expected} != RELEASE_FILES - {'SHA256SUMS'}:
        raise Rejected('Unexpected native runtime checksum inventory')
    run(['sha256sum', '--strict', '-c', 'SHA256SUMS'], cwd=release, timeout=180)
    return manifest['image']


def inventory(root):
    if root.resolve() != root or not root.is_dir():
        raise Rejected('Missing or unsafe deployment data directory')
    entries = {}
    for path in root.rglob('*'):
        mode = path.lstat().st_mode
        if len(entries) >= 50000 or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise Rejected('Unsafe or oversized deployment data directory')
        entries[str(path.relative_to(root))] = digest(path) if stat.S_ISREG(mode) else None
    return entries


def data_unchanged(app, recovery):
    rows = read(recovery / 'manifest.json')
    paths = app.get('data_directories', [])
    if not isinstance(rows, list) or len(rows) != len(paths):
        raise Rejected('Missing or incomplete native recovery manifest')
    for index, (row, name) in enumerate(zip(rows, paths)):
        backup = recovery / 'data' / str(index)
        if row['source'] != name or Path(row['backup']) != backup:
            raise Rejected('Native recovery manifest uses unexpected paths')
        backed_up = inventory(backup)
        if {p: sha for p, sha in backed_up.items() if sha is not None} != row['files']:
            raise Rejected('Native recovery copy failed its checksum verification')
        if inventory(Path(name)) != backed_up:
            return False
    return True


def remove_pending(path):
    path.unlink()
    sync(path.parent)


def recover(app, state, root, pending):
    journal = state / 'native-pending.json'
    previous, candidate = pending['previous'], pending['candidate']
    recovery = Path(pending['recovery'])
    current = (root / 'current').resolve()
    phase = pending.get('phase', 'starting')
    hold = root / 'native-hold'
    if (not SHA.fullmatch(previous) or not SHA.fullmatch(candidate) or previous == candidate
            or current not in {root / 'releases' / previous, root / 'releases' / candidate}
            or recovery.parent != state or not recovery.name.startswith('native-recovery-')
            or recovery.resolve() != recovery or not recovery.is_dir()):
        raise Rejected('Invalid native deployment transaction')
    if phase == 'accepted':
        if current.name != candidate:
            raise Rejected('Accepted release differs from the native deployment pointer')
        deployed = {**pending['deployed'], 'source_sha': candidate, 'previous': previous, 'recovery': str(recovery)}
        write_json(state / 'native-deployed.json', deployed)
        if hold.exists():
            remove_pending(hold)
        remove_pending(journal)
        old = Path(pending['old_recovery'])
        if old.parent == state and old.name.startswith('native-recovery-') and old != recovery and not old.is_symlink():
            shutil.rmtree(old, ignore_errors=True)
        return
    if phase == 'data_changed':
        raise Rejected('Candidate may have changed application data; reconcile it before choosing a release')
    if phase not in {'preparing', 'starting', 'rollback'} or (phase in {'preparing', 'rollback'} and current.name != previous):
        raise Rejected('Unrecognized native recovery phase')
    if phase == 'starting':
        write_json(hold, {'candidate': candidate, 'recovery': str(recovery)})
    CANDIDATE_START.unlink(missing_ok=True)
    if phase != 'rollback':
        systemctl('stop', UNITS)
    if phase == 'starting':
        if not data_unchanged(app, recovery):
            write_json(journal, {**pending, 'phase': 'data_changed'})
            raise Rejected('Candidate may have changed application data; reconcile it before choosing a release')
        release_identity(root / 'releases' / previous, app, previous)
        switch(root, 'current', root / 'releases' / previous)
    write_json(journal, {**pending, 'phase': 'rollback'})
    if hold.exists():
        remove_pending(hold)
    systemctl('start', UNITS)
    probe(app, attempts=15)
    write_json(state / 'native-failed.json', pending)
    remove_pending(journal)


def promote(app, state, root, current, release, deployed):
    journal = state / 'native-pending.json'
    hold = root / 'native-hold'
    recovery_capacity(app, state, include_code=False)
    recovery = Path(tempfile.mkdtemp(prefix='native-recovery-', dir=state))
    transaction = {'previous': current.name, 'candidate': release.name, 'recovery': str(recovery), 'phase': 'preparing'}
    write_json(journal, transaction)
    try:
        systemctl('stop', UNITS)
        recovery_capacity(app, recovery, include_code=False)
        write_json(recovery / 'manifest.json', snapshot_directories(app, recovery / 'data'))
        if not data_unchanged(app, recovery):
            raise Rejected('Application data changed during the stopped backup')
        write_json(hold, {'candidate': release.name, 'recovery': str(recovery)})
        write_json(journal, {**transaction, 'phase': 'starting'})
        switch(root, 'current', release)
        write_json(CANDIDATE_START, {'candidate': release.name})
        try:
            systemctl('start', UNITS)
        finally:
            CANDIDATE_START.unlink(missing_ok=True)
        probe(app, attempts=20)
        prior = read(state / 'native-deployed.json', {}).get('recovery', '/')
        write_json(journal, {**transaction, 'phase': 'accepted', 'deployed': deployed, 'old_recovery': prior})
    except (Exception, KeyboardInterrupt):
        recover(app, state, root, read(journal))
        raise Rejected('Candidate failed native acceptance; previous release restored') from None
    recover(app, state, root, read(journal))


def poll(app, state, apply):
    root = Path(app['root'])
    journal = state / 'native-pending.json'
    failed = state / 'native-failed.json'
    try:
        with locks([state / 'poll.lock', *app['locks']]):
            if journal.exists():
                if not apply:
                    return status(state, app, 'attention', reason='Native deployment requires recovery')
                recover(app, state, root, read(journal))
            if (root / 'native-hold').exists() or CANDIDATE_START.exists():
                raise Rejected('Native service has a launch hold without an active transaction')
            if not app['enabled']:
                return status(state, app, 'disabled')
            pointer = root / 'current'
            current = pointer.resolve()
            if not pointer.is_symlink() or current.parent != root / 'releases' or not SHA.fullmatch(current.name):
                raise Rejected('Cannot identify the active native release')
            probe(app)
            source = Source(app, state)
            head = source.sync()
            if head == current.name:
                if apply:
                    updater.refresh(source, head, state)
                return status(state, app, 'current', deployed_sha=head)
            candidate = source.candidate(current.name, head=head)
            if not candidate or candidate['head_sha'] != head:
                raise Deferred('Waiting for the exact branch head')
            if read(failed, {}).get('candidate') == head:
                return status(state, app, 'quarantined', deployed_sha=current.name, candidate_sha=head)
            verified = source.verified(candidate)
            policy_path = head + ':deploy/auto-deploy.json'
            if source.git('ls-tree', head, '--', 'deploy/auto-deploy.json'):
                policy = json.loads(source.git('show', policy_path))
                if policy.get('version') != 1 or policy.get('automatic') is not True:
                    raise Deferred('This release declares a coordinated deployment requirement')
            if not apply:
                return status(state, app, 'ready', deployed_sha=current.name, candidate_sha=head,
                              run_id=candidate['id'], route=verified['route'])
            release_identity(current, app, current.name)
            with tempfile.TemporaryDirectory(dir=root / 'releases') as temporary:
                work = Path(temporary)
                archive = work / 'delivery.zip'
                asset = source.artifact(verified, archive, name='native-runtime')
                staged = work / 'runtime'
                if unpack_zip(archive, staged) != RELEASE_FILES:
                    raise Rejected('Unexpected native delivery contents')
                image = release_identity(staged, app, head)
                metadata_zip = work / 'image-metadata.zip'
                source.artifact(verified, metadata_zip, name=app['image_artifact'])
                if unpack_zip(metadata_zip, work / 'metadata', limit=64 * 1024) != {'image-metadata.json'}:
                    raise Rejected('Unexpected image evidence contents')
                metadata = read(work / 'metadata/image-metadata.json')
                if (metadata.get('repository') != app['repository'] or metadata.get('revision') != head
                        or image != metadata.get('image', '') + '@' + metadata.get('digest', '')):
                    raise Rejected('Native runtime and source image evidence disagree')
                release = root / 'releases' / head
                if release.exists():
                    if (release / 'SHA256SUMS').read_bytes() != (staged / 'SHA256SUMS').read_bytes():
                        raise Rejected('Immutable release already exists with a different digest')
                    release_identity(release, app, head)
                else:
                    staged.rename(release)
                    sync(release.parent)
                engine = updater.prepare(source, verified, work / 'updater')
                if source.sync() != head:
                    raise Deferred('Branch advanced during preparation')
                promote(app, state, root, current, release,
                        {'image': image, 'asset_sha256': asset, 'build': candidate['id']})
                updater.activate(engine, verified)
            return status(state, app, 'current', deployed_sha=head)
    except Deferred as error:
        if not journal.exists():
            return status(state, app, 'waiting', reason=str(error))
        return status(state, app, 'attention', reason=str(error))
    except Rejected as error:
        return status(state, app, 'attention', reason=str(error))
    except Exception as error:
        return status(state, app, 'attention', reason='Native updater error: ' + type(error).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('poll', 'status', 'retry', 'check'))
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    config = load_config(args.config)
    app = {**config['application'], 'kind': 'systemd', 'units': UNITS}
    state_root = Path(config.get('state_root', str(STATE)))
    state = state_root / app['id']
    if args.command == 'check':
        print(json.dumps({'project': PROJECT['name'], 'configuration': 'valid', 'state_root': str(state_root)}))
        return 0
    if args.command == 'status':
        print(json.dumps(read(state / 'status.json', {'application': app['id'], 'state': 'not_checked'}),
                         ensure_ascii=False, indent=2))
        return 0
    if args.command == 'retry':
        with locks([state / 'poll.lock', *app['locks']]):
            journal = state / 'native-pending.json'
            if journal.exists():
                recover(app, state, Path(app['root']), read(journal))
            (state / 'native-failed.json').unlink(missing_ok=True)
        return 0
    result = poll(app, state, args.apply)
    return int(result['state'] in {'attention', 'quarantined'})


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (Deferred, Rejected) as error:
        sys.exit(str(error))
