"""只在本机运行的备份调度；不进行网络请求或删除旧备份。"""
import json
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .backup import create_bundle


class BackupService:
    def __init__(self, db, state_path):
        self.db, self.path = db, Path(state_path)
        self.state = {'directory':str(Path(db.db_name).parent/'backups'),'last_success':None,'last_bundle':None,'error':'','last_attempt':None}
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

    def create(self, reason='自动', clock=None):
        with self.lock:
            self.busy=True
            stamp=clock or datetime.now(timezone.utc)
            self.state['last_attempt']=stamp.isoformat()
            try:
                folder=create_bundle(self.db,self.state['directory'],reason,stamp)
                self.state.update(last_success=stamp.isoformat(),last_bundle=str(folder),error='')
                self.save()
                return folder
            except Exception as exc:
                self.state['error']=str(exc)
                try:self.save()
                except OSError:pass
                raise
            finally:self.busy=False
