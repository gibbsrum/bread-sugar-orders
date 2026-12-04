"""只在本机运行的备份调度及保留策略。"""
import json
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .backup import create_bundle
from .backup_retention import prune_backups, retention_candidates


class BackupService:
    def __init__(self, db, state_path, runtime_log=None):
        self.db, self.path = db, Path(state_path)
        self.runtime_log = runtime_log
        self.state = {'directory':str(Path(db.db_name).parent/'backups'),'last_success':None,'last_bundle':None,'error':'','last_attempt':None}
        self.state.update(retention_enabled=False, retention_error='')
        if self.path.exists(): self.state.update(json.loads(self.path.read_text(encoding='utf-8')))
        self.lock = threading.Lock()
        self.busy = False

    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(self.path)

    def due(self, clock=None):
        now=clock or datetime.now(timezone.utc)
        if self.busy:return False
        if self.state['error'] and self.state['last_attempt']:
            last=datetime.fromisoformat(self.state['last_attempt'])
            if timedelta(0)<=now-last<timedelta(minutes=15):return False
        if not self.state['last_success']:return True
        age=now-datetime.fromisoformat(self.state['last_success'])
        return age>=timedelta(hours=6) or age<timedelta(0)

    def preview_retention(self):
        with self.lock:
            root = Path(self.state['directory']).resolve()
            if not root.is_dir():
                return []
            protected = (Path(self.state['last_bundle']).resolve(),) if self.state['last_bundle'] else ()
            return retention_candidates(root, datetime.now(timezone.utc), protected, self.db.shop)

    def create(self, reason='自动', clock=None):
        with self.lock:
            self.busy=True
            stamp=clock or datetime.now(timezone.utc)
            self.state['last_attempt']=stamp.isoformat()
            try:
                folder=create_bundle(self.db,self.state['directory'],reason,stamp)
                self.state.update(last_success=stamp.isoformat(),last_bundle=str(folder),error='')
                self.save()
                if self.runtime_log:
                    self.runtime_log.write('本地备份', summary=reason)
                if self.state['retention_enabled']:
                    try:
                        removed = prune_backups(folder.parent, stamp, (folder,), self.db.shop)
                        self.state['retention_error'] = ''
                        if self.runtime_log and removed:
                            self.runtime_log.write('备份清理', summary=f'清理 {removed} 份')
                    except (OSError, RuntimeError) as exc:
                        self.state['retention_error'] = str(exc)
                        if self.runtime_log:
                            self.runtime_log.write('备份清理', False)
                    try:
                        self.save()
                    except OSError:
                        self.state['retention_error'] = '无法保存清理状态'
                return folder
            except Exception as exc:
                self.state['error']=str(exc)
                if self.runtime_log:
                    self.runtime_log.write('本地备份', False, reason)
                try:self.save()
                except OSError:pass
                raise
            finally:self.busy=False
