"""每台电脑的操作偏好，不参与业务云同步。"""
import json
import re
from pathlib import Path

DEFAULTS = {'mode': 'F6', 'discount': 'F7', 'confirm': 'F8', 'cancel': 'Escape', 'undo': 'Control-z', 'voice': 'F9'}
LABELS = {'mode': '切换模式', 'discount': '快速折扣', 'confirm': '确认再录一件', 'cancel': '取消待配对', 'undo': '撤销最近录入', 'voice': '语音开关'}


def validate_keys(keys):
    if set(keys) != set(DEFAULTS):
        raise ValueError('快捷键配置不完整')
    normalized = {}
    for action, key in keys.items():
        key = key.strip().replace('<', '').replace('>', '')
        if not re.fullmatch(r'(?:F(?:[1-9]|1[0-2])|Escape|(?:Control|Alt|Shift)-(?:[a-z0-9]|F(?:[1-9]|1[0-2])))', key):
            raise ValueError('请使用F1至F12、Escape或Control-z等组合，避免占用普通扫码字符')
        normalized[action] = key
    if len(set(normalized.values())) != len(normalized):
        raise ValueError('快捷键不能重复')
    return normalized


class Preferences:
    def __init__(self, path):
        self.path = Path(path)
        self.value = {'keys': dict(DEFAULTS), 'voice_enabled': True, 'rate': 2, 'volume': 100}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.value.update(data)
            self.value['keys'] = validate_keys(self.value['keys'])

    def save(self):
        self.value['keys'] = validate_keys(self.value['keys'])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.value, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(self.path)
