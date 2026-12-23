"""Pull a verified Railway SQLite online backup to an independently stored local copy."""
import argparse
import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from urllib.request import build_opener, HTTPRedirectHandler
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

try:
    from .state_backup import verify_restore
except ImportError:
    from state_backup import verify_restore


EXPORT_SCRIPT = '''import base64, hashlib, json, os, tempfile, re, io, zipfile
from contextlib import nullcontext
from pathlib import Path
from state_backup import create_backup
from business_data import report_path
from business_files import report_lock
source = Path(os.environ.get('DASHBOARD_STATE_PATH', '/data/control.sqlite3')).resolve(strict=True)
report = report_path()
with tempfile.TemporaryDirectory(prefix='dashboard-backup-export-') as folder, (report_lock(report) if report.is_file() else nullcontext()):
    backup = Path(folder) / 'copy.sqlite3'
    summary = create_backup(source, backup)
    content = backup.read_bytes()
    payload = {'content': base64.b64encode(content).decode('ascii'), 'file_sha256': hashlib.sha256(content).hexdigest(), 'content_sha256': summary['content_sha256']}
    if report.is_file():
        block = io.BytesIO()
        with zipfile.ZipFile(block, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path in [report, *sorted(report.parent.glob(report.stem + '.*.json'))]:
                suffix = path.name[len(report.stem):]
                if not re.fullmatch(r'([.][0-9]{4}[.][a-f0-9]{64}([.](revision|full))?)?[.]json', suffix):
                    continue
                if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
                    raise ValueError('Invalid business file')
                archive.writestr('business-report' + suffix, path.read_bytes())
        payload['reports'] = base64.b64encode(block.getvalue()).decode('ascii')
        payload['reports_sha256'] = hashlib.sha256(block.getvalue()).hexdigest()
    print('DASHBOARD_BACKUP_JSON=' + json.dumps(payload))
'''


def _utcnow():
    return datetime.now(timezone.utc).isoformat()


def _write_json(path, data):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=True)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _job_lock(directory):
    # OS locks are released on process exit/crash; an existing lock file is harmless.
    lock = directory / '.backup-job.lock'
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'r+b') as stream:
        if os.name == 'nt':
            import msvcrt
            if lock.stat().st_size == 0:
                stream.write(b'0')
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == 'nt':
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _wake(config):
    """Wake the configured dashboard for this backup only. Never send SSH credentials by HTTP."""
    host = config.get('dashboard_host')
    if not host:
        return
    if not re.fullmatch(r'[a-z0-9-]+\.up\.railway\.app', host):
        raise ValueError('Invalid Railway dashboard hostname')
    try:
        with build_opener(_NoRedirect()).open('https://' + host + '/api/health/live', timeout=25) as response:
            if response.status == 200 and json.loads(response.read(512)).get('status') == 'ok':
                return
    except (OSError, ValueError, AttributeError):
        pass
    # A network restriction on the public endpoint need not block Railway SSH.


def _remote(config, script):
    encoded = base64.b64encode(script.encode('utf-8')).decode('ascii')
    export = script == EXPORT_SCRIPT
    interpreter = 'python /app/runtime_entrypoint.py python -' if export else 'python'
    command = [config['npx_path'], '--yes', '@railway/cli@5.57.9', 'ssh',
               '--project', config['project'], '--service', config['service'],
               '--environment', config['environment'], '--',
               f'printf %s {encoded} | base64 -d | {interpreter}']
    prefix = 'DASHBOARD_BACKUP_JSON=' if export else 'BACKUP_RECEIPT_OK'
    for attempt in range(3):
        if attempt:
            time.sleep(attempt * 3)
        if export or attempt:
            _wake(config)
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                    timeout=95, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            continue
        # A sleeping deployment can return a CLI account summary and exit 0.
        # Only accept output from the requested command. Never log CLI streams.
        if not result.returncode and any(line.startswith(prefix) for line in result.stdout.splitlines()):
            return result.stdout
    raise RuntimeError('Railway backup transport failed')


def _publish_receipt(config, receipt, remote):
    encoded = base64.b64encode(json.dumps(receipt).encode('utf-8')).decode('ascii')
    script = f'''import base64, os, tempfile
from pathlib import Path
source = Path(os.environ.get('DASHBOARD_STATE_PATH', '/data/control.sqlite3')).resolve(strict=True)
stat = source.stat()
destination = source.with_name('backup-health.json')
fd, temporary = tempfile.mkstemp(prefix='.backup-health-', dir=source.parent)
try:
    with os.fdopen(fd, 'wb') as stream:
        stream.write(base64.b64decode('{encoded}'))
    if hasattr(os, 'chown'):
        os.chown(temporary, stat.st_uid, stat.st_gid)
    os.chmod(temporary, 0o600)
    os.replace(temporary, destination)
finally:
    Path(temporary).unlink(missing_ok=True)
print('BACKUP_RECEIPT_OK')
'''
    if 'BACKUP_RECEIPT_OK' not in remote(config, script):
        raise RuntimeError('Backup receipt publication failed')


def _verify_reports(snapshot, content, expected):
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError('Business archive transfer checksum differs')
    with closing(sqlite3.connect(snapshot.as_uri() + '?mode=ro', uri=True)) as db:
        required = {'business-report.json'}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='business_year_events'").fetchone():
            required.update(f'business-report.{year}.{key}.revision.json'
                            for year, key in db.execute('SELECT DISTINCT year, file_key FROM business_year_events'))
    with ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or not required.issubset(names):
            raise ValueError('Missing or duplicate Bravo snapshot')
        for info in archive.infolist():
            if (info.file_size > 4 * 1024 * 1024 or
                    not re.fullmatch(r'business-report(\.\d{4}\.[a-f0-9]{64}(\.(revision|full))?)?\.json', info.filename)):
                raise ValueError('Invalid Bravo snapshot')
            report = json.loads(archive.read(info).decode('utf-8-sig'))
            if not isinstance(report.get('year'), int) or not isinstance(report.get('months'), list):
                raise ValueError('Invalid Bravo content')
            if info.filename.endswith('.revision.json'):
                digest = hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                                   separators=(',', ':')).encode('utf-8')).hexdigest()
                if info.filename != f"business-report.{report['year']}.{digest}.revision.json":
                    raise ValueError('Incorrect Bravo revision')
        return len(names)


def _prune(directory, entries, keep):
    """Delete only this job's unmodified, manifest-owned direct children."""
    retained = entries[-keep:]
    for record in entries[:-keep]:
        name = record.get('file', '')
        if not re.fullmatch(r'control-auto-\d{8}T\d{12}Z-[a-f0-9]{8}\.sqlite3', name):
            retained.insert(0, record)
            continue
        path = directory / name
        paths = [(path, record.get('file_sha256'))]
        if record.get('reports_sha256'):
            paths.append((path.with_suffix('.bravo.zip'), record['reports_sha256']))
        if any(file.is_symlink() or file.resolve().parent != directory.resolve()
               or (file.exists() and hashlib.sha256(file.read_bytes()).hexdigest() != expected)
               for file, expected in paths):
            retained.insert(0, record)
            continue
        for file, _ in paths:
            file.unlink(missing_ok=True)
    return retained


def run_backup(config, *, remote=_remote):
    directory = Path(config['destination']).resolve()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    keep = config.get('keep', 30)
    if type(keep) is not int or not 2 <= keep <= 365:
        raise ValueError('Backup retention must be between 2 and 365 files')
    with _job_lock(directory):
        receipt_file = directory / 'backup-health.json'
        try:
            receipt = json.loads(receipt_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            receipt = {}
        receipt.update(schema=1, enabled=config.get('schedule_enabled') is True,
                       last_attempt_at=_utcnow(), last_error=None)
        destination = None
        companion = None
        report_count = 0
        verified = False
        stage = 'backup_transport'
        try:
            output = remote(config, EXPORT_SCRIPT)
            stage = 'backup_transfer'
            line = next((line for line in output.splitlines() if line.startswith('DASHBOARD_BACKUP_JSON=')), None)
            if not line or len(line) > 280_000_000:
                raise ValueError('Invalid backup export')
            payload = json.loads(line.split('=', 1)[1])
            content = base64.b64decode(payload['content'], validate=True)
            file_hash = hashlib.sha256(content).hexdigest()
            if file_hash != payload['file_sha256']:
                raise ValueError('Backup transfer checksum differs')
            stage = 'backup_storage'
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            destination = directory / f'control-auto-{stamp}-{uuid.uuid4().hex[:8]}.sqlite3'
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            # The exported snapshot is closed and standalone. Normalize its journal
            # so restore checks never leave WAL/SHM sidecars in the retained archive.
            with closing(sqlite3.connect(destination)) as copy:
                copy.execute('PRAGMA journal_mode=DELETE')
            stage = 'backup_restore'
            restored = verify_restore(destination)
            if restored['content_sha256'] != payload['content_sha256']:
                raise ValueError('Restored contents differ from source snapshot')
            if config.get('include_business') or 'reports' in payload:
                stage = 'backup_bravo'
                block = base64.b64decode(payload['reports'], validate=True)
                with destination.with_suffix('.bravo.zip').open('xb') as handle:
                    companion = destination.with_suffix('.bravo.zip')
                    handle.write(block)
                    handle.flush()
                    os.fsync(handle.fileno())
                report_count = _verify_reports(destination, companion.read_bytes(), payload['reports_sha256'])
            verified = True
            stage = 'backup_manifest'
            file_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
            manifest = directory / 'managed-backups.json'
            entries = json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else []
            if not isinstance(entries, list):
                raise ValueError('Invalid backup manifest')
            entries.append({'file': destination.name, 'file_sha256': file_hash, 'created_at': _utcnow()})
            if companion:
                entries[-1]['reports_sha256'] = payload['reports_sha256']
            # Commit ownership before pruning. A crash can leave extra copies, never remove the newest one.
            _write_json(manifest, entries)
            entries = _prune(directory, entries, keep)
            _write_json(manifest, entries)
            receipt.update(last_success_at=_utcnow(), restore_verified=True, offsite_verified=True)
            _write_json(receipt_file, receipt)
            stage = 'backup_receipt'
            _publish_receipt(config, receipt, remote)
            return {'ok': True, 'restore_verified': True, 'offsite_verified': True,
                    'business_files': report_count,
                    'retained_backups': len(entries), 'last_success_at': receipt['last_success_at']}
        except Exception:
            if companion and not verified:
                companion.unlink(missing_ok=True)
            if destination is not None and not verified:
                destination.unlink(missing_ok=True)
            receipt.update(last_error=stage)
            _write_json(receipt_file, receipt)
            if stage != 'backup_receipt':
                try:
                    _publish_receipt(config, receipt, remote)
                except Exception:
                    pass
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
        result = run_backup(config)
    except Exception:
        print(json.dumps({'ok': False, 'message': 'Backup failed; inspect scheduler and backup-health.json. No live database was replaced.'}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
