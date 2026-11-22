"""每台电脑的操作偏好，不参与业务云同步。"""
import json
import re
from colorsys import hls_to_rgb
from pathlib import Path

DEFAULTS = {'mode': 'F6', 'discount': 'F7', 'confirm': 'F8', 'cancel': 'Escape', 'undo': 'Control-z', 'voice': 'F9'}
LABELS = {'mode': '切换模式', 'discount': '快速折扣', 'confirm': '确认再录一件', 'cancel': '取消待配对', 'undo': '撤销最近录入', 'voice': '语音开关'}

GROUP_BACKGROUNDS = (
    '#FFC3C8', '#B9E2FF', '#B8E8CA', '#FFE39D', '#D8C7FF', '#FFCDA8',
    '#AFE7E4', '#F5BCE0', '#DCEAA3', '#C3CCFF', '#E9CBAC', '#C9E8F5',
)


def group_backgrounds():
    yield from GROUP_BACKGROUNDS
    for lightness in (0.76, 0.85, 0.69, 0.80, 0.73, 0.88):
        for saturation in (0.72, 0.50, 0.90):
            for index in range(360):
                hue = (index * 137 % 360) / 360
                channels = hls_to_rgb(hue, lightness, saturation)
                yield '#' + ''.join(f'{round(channel * 255):02X}' for channel in channels)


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
        self.value = {'keys': dict(DEFAULTS), 'voice_enabled': True, 'rate': 2, 'volume': 100,
                      'buyer_group_backgrounds': {}}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.value.update(data)
            self.value['keys'] = validate_keys(self.value['keys'])

    def assign_buyer_group_backgrounds(self, masters):
        backgrounds = self.value['buyer_group_backgrounds']
        missing = list(dict.fromkeys(master for master in masters if master not in backgrounds))
        if missing:
            used = set(backgrounds.values())
            available = group_backgrounds()
            for master in missing:
                color = next(color for color in available if color not in used)
                backgrounds[master] = color
                used.add(color)
            self.save()
        return backgrounds

    def save(self):
        self.value['keys'] = validate_keys(self.value['keys'])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.value, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(self.path)
