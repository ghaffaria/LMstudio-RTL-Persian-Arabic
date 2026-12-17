#!/usr/bin/env python3
"""Manual, local-only LM Studio RTL manager. Python 3.9+, macOS standard library."""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

BASE = Path(__file__).resolve().parent
DEFAULT_APP = Path('/Applications/LM Studio.app')
DEFAULT_STATE = Path.home() / 'Library/Application Support/LM Studio RTL Manager'
ASSETS = ('lmstudio-local-rtl.css', 'lmstudio-local-rtl.js', 'lmstudio-local-vazirmatn.ttf')
NAMES = ('index.html',) + ASSETS
TAG = '<link data-lm-local-rtl rel="stylesheet" href="./lmstudio-local-rtl.css"><script defer src="./lmstudio-local-rtl.js"></script>'


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def atomic(path, data, mode=0o644):
    """Never truncate an application file in place."""
    fd, tmp = tempfile.mkstemp(prefix='.rtl-manager-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save(path, data):
    atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode())


@contextlib.contextmanager
def lock(state):
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'manager.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('یک اجرای دیگر ابزار فعال است.')
        yield


def running(app):
    result = subprocess.run(['/bin/ps', '-axo', 'pid=,comm='], capture_output=True, text=True, check=True)
    prefix = str(app.resolve()) + '/Contents/'
    return [int(line.strip().split(None, 1)[0]) for line in result.stdout.splitlines()
            if len(line.strip().split(None, 1)) == 2 and line.strip().split(None, 1)[1].startswith(prefix)]


def closed(app):
    if running(app):
        raise Refused('LM Studio یا پردازش کمکی آن باز است. خودتان برنامه را با Quit ببندید و دوباره اجرا کنید؛ ابزار برنامه را نمی‌بندد.')


def package():
    expected = read_json(BASE / 'payload-hashes.json')
    data = {n: (BASE / 'payload' / n).read_bytes() for n in ASSETS}
    if set(expected) != set(ASSETS) or any(sha(data[n]) != expected[n] for n in ASSETS):
        raise Refused('فایل‌های همراه ابزار تغییر کرده‌اند؛ نصب متوقف شد.')
    return data


def inspect(app):
    app = app.resolve()
    contents = app / 'Contents'
    info = plistlib.loads((contents / 'Info.plist').read_bytes())
    if info.get('CFBundleIdentifier') != 'ai.elementlabs.lmstudio':
        raise Refused('این بسته، LM Studio شناخته‌شده نیست.')
    resources = contents / 'Resources/app'
    meta = read_json(resources / 'package.json')
    if meta.get('name') != 'lm-studio' or meta.get('main') != './.webpack/main/index.js':
        raise Refused('ساختار راه‌اندازی برنامه تغییر کرده است؛ نیاز به بررسی دستی دارد.')
    renderer = resources / '.webpack/renderer'
    for name in NAMES:
        p = renderer / name
        if p.is_symlink() or (p.exists() and not p.is_file()):
            raise Refused('مسیر غیرعادی یا پیوند نمادین در فایل‌های هدف: ' + name)
    if not renderer.resolve().is_relative_to(app):
        raise Refused('مسیر renderer خارج از بستهٔ برنامه است.')
    html = (renderer / 'index.html').read_bytes()
    text = html.decode('utf-8')
    if not re.search(r'<div\b[^>]*\bid=[\"\x27]root[\"\x27]', text) or text.count('</head>') != 1:
        raise Refused('قالب HTML با پچ سازگار نیست.')
    if 'main_window.js' not in text or not (renderer / 'main_window.js').is_file():
        raise Refused('بارگذار main_window.js شناسایی نشد.')
    js = (renderer / 'main_window.js').read_bytes()
    decoded = re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m[1], 16)), js.decode('utf-8'))
    for token in ('markdown-body', 'data-message-index', 'Chat input', 'aria-label'):
        if token not in decoded:
            raise Refused('ساختار گفتگو یا ورودی تغییر کرده؛ نشانه پیدا نشد: ' + token)
    if text.count(TAG) > 1:
        raise Refused('اتصال پچ تکراری است؛ نیاز به بررسی دستی دارد.')
    clean = text.replace(TAG, '')
    if any(t in clean for t in ('data-lm-local-rtl', 'rtl-patch.js', 'rtl-patch.css', 'lmstudio-local-rtl')):
        raise Refused('پچ دیگری یا اتصال ناشناخته در HTML وجود دارد.')
    payload = package()
    for name in ASSETS:
        p = renderer / name
        if p.exists() and p.read_bytes() != payload[name]:
            raise Refused('فایل هم‌نام با محتوای متفاوت وجود دارد: ' + name)
    desired = dict(payload)
    desired['index.html'] = clean.replace('</head>', TAG + '</head>', 1).encode('utf-8')
    return {'app': str(app), 'version': info.get('CFBundleShortVersionString'),
            'build': info.get('CFBundleVersion'), 'renderer': str(renderer),
            'main_sha256': sha(js), 'html': html, 'desired': desired,
            'patched': all((renderer / n).exists() and (renderer / n).read_bytes() == desired[n] for n in NAMES)}


def manifests(state):
    return sorted((state / 'backups').glob('*/manifest.json'), reverse=True)


def latest_active(state, app):
    for path in manifests(state):
        m = read_json(path)
        if m['app'] == str(app.resolve()) and m['status'] in ('installed', 'pending', 'restoring'):
            return path, m
    return None, None


def check(app, state):
    report = inspect(app)
    path, m = latest_active(state, app)
    active_match = m and m['status'] == 'installed' and m['main_sha256'] == report['main_sha256'] and m['version'] == report['version']
    return {'version': report['version'], 'compatible_structure': True,
            'running': bool(running(app)), 'patch_present': report['patched'],
            'managed_backup': str(path.parent) if active_match else None,
            'note': 'سازگاری ساختاری تأیید شد؛ نمایش نسخه‌های جدید پس از نصب باید بررسی شود.'}


def install(app, state):
    closed(app)
    with lock(state):
        report = inspect(app)
        path, active = latest_active(state, app)
        if active and active['status'] in ('pending', 'restoring'):
            raise Refused('عملیات قبلی ناتمام است؛ ابتدا بازگردانی همان پشتیبان را اجرا کنید.')
        if report['patched'] and active and active['version'] == report['version'] and active['main_sha256'] == report['main_sha256']:
            return {'result': 'already_installed', 'backup': str(path.parent)}
        renderer = Path(report['renderer'])
        identity = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + uuid.uuid4().hex[:8]
        folder = state / 'backups' / identity
        folder.mkdir(parents=True)
        entries = {}
        # Adopt only an exact, recognized copy of this patch. Derive a clean
        # baseline from this installation's own HTML; never ship vendor HTML.
        adopt = report['patched']
        for n in NAMES:
            p = renderer / n
            data = p.read_bytes() if p.exists() else None
            mode = stat.S_IMODE(p.stat().st_mode) if p.exists() else 0o644
            if data is not None:
                (folder / ('before-' + n)).write_bytes(data)
            restore = data
            if adopt:
                restore = report['html'].decode('utf-8').replace(TAG, '').encode('utf-8') if n == 'index.html' else None
            if restore is not None:
                (folder / ('restore-' + n)).write_bytes(restore)
            entries[n] = {'before_sha256': sha(data) if data is not None else None,
                          'restore_sha256': sha(restore) if restore is not None else None,
                          'installed_sha256': sha(report['desired'][n]), 'mode': mode}
        m = {k: report[k] for k in ('app', 'version', 'build', 'renderer', 'main_sha256')}
        m.update(status='pending', files=entries, existing_patch_adopted=adopt, id=identity)
        mp = folder / 'manifest.json'
        save(mp, m)
        changed = []
        try:
            closed(app)
            fresh = inspect(app)
            if any(fresh[k] != report[k] for k in ('html', 'version', 'build', 'main_sha256')):
                raise Refused('فایل برنامه در حین بررسی تغییر کرد.')
            for n in ASSETS + ('index.html',):
                atomic(renderer / n, report['desired'][n], entries[n]['mode'])
                changed.append(n)
            if not inspect(app)['patched']:
                raise Refused('بررسی نصب موفق نبود.')
        except BaseException:
            for n in reversed(changed):
                target = renderer / n
                if entries[n]['before_sha256'] is None:
                    target.unlink(missing_ok=True)
                else:
                    atomic(target, (folder / ('before-' + n)).read_bytes(), entries[n]['mode'])
            m['status'] = 'rolled_back'
            save(mp, m)
            raise
        m['status'] = 'installed'
        save(mp, m)
        return {'result': 'installed', 'version': report['version'], 'backup': str(folder), 'existing_patch_adopted': adopt}


def restore(app, state, backup_id=None):
    closed(app)
    with lock(state):
        if backup_id:
            if Path(backup_id).name != backup_id:
                raise Refused('شناسهٔ پشتیبان نامعتبر است.')
            mp = state / 'backups' / backup_id / 'manifest.json'
            m = read_json(mp)
        else:
            mp, m = latest_active(state, app)
        if not m or m['status'] not in ('installed', 'pending', 'restoring'):
            raise Refused('پشتیبان فعال برای بازگردانی پیدا نشد.')
        if m['app'] != str(app.resolve()) or set(m['files']) != set(NAMES):
            raise Refused('پشتیبان به این برنامه تعلق ندارد.')
        b = app / 'Contents'
        info = plistlib.loads((b / 'Info.plist').read_bytes())
        renderer = b / 'Resources/app/.webpack/renderer'
        main = renderer / 'main_window.js'
        if info.get('CFBundleShortVersionString') != m['version'] or info.get('CFBundleVersion') != m['build'] or sha(main.read_bytes()) != m['main_sha256']:
            raise Refused('برنامه پس از نصب تغییر یا آپدیت کرده است؛ بازگردانی فایل‌های نسخهٔ قدیمی مجاز نیست.')
        if not renderer.resolve().is_relative_to(app.resolve()):
            raise Refused('مسیر renderer خارج از بستهٔ برنامه است.')
        prefix = m.get('restore_source', 'restore-') if m['status'] == 'restoring' else ('before-' if m['status'] == 'pending' else 'restore-')
        key = 'before_sha256' if prefix == 'before-' else 'restore_sha256'
        changes = {}
        for n, r in m['files'].items():
            target = renderer / n
            if target.is_symlink():
                raise Refused('پیوند نمادین در مسیر هدف: ' + n)
            current = sha(target.read_bytes()) if target.exists() else None
            if current not in {r['installed_sha256'], r[key]}:
                raise Refused('فایل پس از نصب تغییر کرده؛ بازگردانی متوقف شد: ' + n)
            data = (mp.parent / (prefix + n)).read_bytes() if r[key] is not None else None
            if data is not None and sha(data) != r[key]:
                raise Refused('پشتیبان آسیب دیده است: ' + n)
            changes[n] = data
        closed(app)
        m['status'] = 'restoring'
        m['restore_source'] = prefix
        save(mp, m)
        for n in NAMES:
            if changes[n] is None:
                (renderer / n).unlink(missing_ok=True)
            else:
                atomic(renderer / n, changes[n], m['files'][n]['mode'])
        for n, data in changes.items():
            target = renderer / n
            if (target.read_bytes() if target.exists() else None) != data:
                raise Refused('بررسی بازگردانی موفق نبود: ' + n)
        m['status'] = 'restored'
        save(mp, m)
        return {'result': 'restored', 'version': m['version'], 'backup': str(mp.parent)}


def main():
    parser = argparse.ArgumentParser(description='ابزار دستی RTL و وزیرمتن برای LM Studio مک')
    parser.add_argument('action', choices=('check', 'install', 'restore', 'backups'))
    parser.add_argument('--app', type=Path, default=DEFAULT_APP)
    parser.add_argument('--state', type=Path, default=DEFAULT_STATE)
    parser.add_argument('--backup', help='شناسهٔ پشتیبان برای بازگردانی')
    parser.add_argument('--json', action='store_true', help='خروجی JSON برای استفادهٔ برنامه‌ای')
    args = parser.parse_args()
    try:
        if args.action == 'check':
            result = check(args.app, args.state)
        elif args.action == 'install':
            result = install(args.app, args.state)
        elif args.action == 'restore':
            result = restore(args.app, args.state, args.backup)
        else:
            result = [{'id': p.parent.name, 'version': read_json(p)['version'], 'status': read_json(p)['status']} for p in manifests(args.state)]
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.action == 'check':
            print('نسخهٔ LM Studio: ' + str(result['version']))
            print('سازگاری ساختاری: تأیید شد')
            print('وضعیت برنامه: ' + ('باز است؛ برای نصب خودتان Quit کنید.' if result['running'] else 'بسته است.'))
            print('پچ RTL و وزیرمتن: ' + ('نصب است.' if result['patch_present'] else 'نیاز به نصب دارد.'))
            print('پشتیبان مدیریت‌شده: ' + (result['managed_backup'] or 'هنوز ثبت نشده؛ با گزینهٔ نصب ثبت می‌شود.'))
            print(result['note'])
        elif args.action == 'backups':
            if not result:
                print('هنوز پشتیبان مدیریت‌شده‌ای ثبت نشده است.')
            for item in result:
                print(item['id'] + ' | ' + item['version'] + ' | ' + item['status'])
        else:
            messages = {'installed': 'نصب و بررسی فایل‌ها موفق بود.',
                        'already_installed': 'همین پچ از قبل نصب و پشتیبان‌گیری شده است؛ تغییری لازم نبود.',
                        'restored': 'بازگردانی و بررسی فایل‌ها موفق بود.'}
            print(messages[result['result']])
            print('پشتیبان: ' + result['backup'])
            if result.get('existing_patch_adopted'):
                print('پچ موجود شناسایی شد؛ نسخهٔ قابل بازگردانی از HTML همین نصب، بدون اتصال پچ، ذخیره شد.')
    except (Refused, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print('متوقف شد: ' + str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
