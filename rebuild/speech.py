"""Windows常驻语音进程，任何新动作取消上次播报；不创建语音队列。"""
import base64
import json
import platform
import subprocess
from pathlib import Path


class Speech:
    def __init__(self):
        self.process = None

    def say(self, text, rate=2, volume=100):
        if platform.system() == 'Windows':
            if self.process is None or self.process.poll() is not None:
                script = Path(__file__).with_name('voice.ps1').read_text(encoding='utf-8')
                encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
                self.process = subprocess.Popen(['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    text=True, encoding='ascii', creationflags=0x08000000)
            self.process.stdin.write(json.dumps({'text': text, 'rate': int(rate), 'volume': int(volume)}, ensure_ascii=True)+'\n')
            self.process.stdin.flush()
        elif platform.system() == 'Darwin':
            self.close()
            if text:
                # say accepts volume through its speech markup; escape user text as plain content.
                safe_text = text.replace('[[', '').replace(']]', '')
                self.process = subprocess.Popen(['say', '-r', str(max(80, 180+int(rate)*18)), f'[[volm {int(volume)/100:.2f}]]'+safe_text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        if platform.system() == 'Windows' and self.process and self.process.poll() is None:
            self.say('')
        else:
            self.close()

    def close(self):
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                try: self.process.kill()
                except OSError: pass
            self.process = None
