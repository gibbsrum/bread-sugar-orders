"""仅管理当前目录中可验证的标准本地备份。"""
import re
import shutil
import sqlite3
from datetime import datetime, timedelta

from .backup import verify_bundle
from .time_display import BEIJING


POLICY = '最近24小时全部保留；14天内每天一份；56天内每周一份；至少保留最近三份。手动备份同样适用。'


def retention_candidates(root, now, protected=(), shop="bread"):
    verified = []
    for folder in root.iterdir():
        if (not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}', folder.name)
                or folder.is_symlink() or folder.is_junction() or not folder.is_dir()):
            continue
        try:
            manifest = verify_bundle(folder, shop)
            children = list(folder.iterdir())
            if {p.name for p in children} != {*manifest['files'], 'manifest.json'}:
                continue
            if any(p.is_symlink() or not p.is_file() for p in children):
                continue
            stamp = datetime.fromisoformat(manifest['created_at'])
            if stamp.utcoffset() is None:
                continue
            verified.append((stamp, folder, sum(p.stat().st_size for p in children)))
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error):
            continue

    days, weeks = set(), set()
    candidates = []
    for index, (stamp, folder, size) in enumerate(sorted(verified, reverse=True)):
        age = now - stamp
        local = stamp.astimezone(BEIJING)
        week = local.isocalendar()[:2]
        if age < timedelta(hours=24):
            days.add(local.date())
            continue
        if age < timedelta(days=14):
            retain = local.date() not in days
            days.add(local.date())
        elif age < timedelta(days=56):
            retain = week not in weeks
            weeks.add(week)
        else:
            retain = False
        if not retain and index >= 3 and folder not in protected:
            candidates.append((folder, size))
    return candidates


def prune_backups(root, now, protected=(), shop="bread"):
    candidates = retention_candidates(root, now, protected, shop)
    for folder, _ in candidates:
        if folder.resolve().parent != root or folder.is_symlink() or folder.is_junction():
            raise RuntimeError('备份路径已变化，已停止清理')
        shutil.rmtree(folder)
    return len(candidates)
