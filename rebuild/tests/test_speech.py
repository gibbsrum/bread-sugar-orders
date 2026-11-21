import json
import unittest
from unittest.mock import patch, MagicMock
from rebuild.speech import Speech


class SpeechTests(unittest.TestCase):
    def test_windows_reuses_worker_and_stop_cancels_without_queue(self):
        process=MagicMock(); process.poll.return_value=None
        with patch('rebuild.speech.platform.system', return_value='Windows'), patch('rebuild.speech.subprocess.Popen',return_value=process) as spawn:
            voice=Speech(); voice.say('第一条'); voice.say('第二条'); voice.stop()
            self.assertEqual(spawn.call_count,1)
            payloads=[json.loads(call.args[0]) for call in process.stdin.write.call_args_list]
            self.assertEqual([r['text'] for r in payloads],['第一条','第二条',''])
            self.assertIn('-EncodedCommand',spawn.call_args.args[0])
            voice.close(); process.terminate.assert_called_once()
