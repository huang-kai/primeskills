"""点歌台只展示 BotBuddy 模型，保持技能配置和凭据独立。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from helpers import load_entry

ROOT = Path(__file__).resolve().parents[1]


class ModelSummaryTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry(ROOT, 'src/configuration/models.py')

    def test_reads_actual_models_without_reading_providers_or_writing_config(self):
        ui = Mock()
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            (home / 'cfg').mkdir()
            config = home / 'cfg/config.yaml'
            config.write_text('asr: {model: qianwen:current-asr}\nllm: qianwen:vendor/chat-model\ntts: {model: qianwen:current-tts}\n')
            config.chmod(0o600)
            before = config.read_bytes()
            with patch.object(self.module, 'buddy_home', return_value=home):
                self.module.show_buddy_models(ui)
            self.assertEqual(config.read_bytes(), before)
            self.assertEqual(list((home / 'cfg').iterdir()), [config])
        output = str(ui.info.call_args_list)
        for model in ('current-asr', 'vendor/chat-model', 'current-tts'):
            self.assertIn(model, output)
        ui.ask.assert_not_called()

    def test_missing_and_invalid_models_are_explained_without_blocking_setup(self):
        ui = Mock()
        with patch.object(self.module, 'read_config', return_value={'asr': {'model': '\x1bprivate-invalid'}}):
            self.module.show_buddy_models(ui)
        self.assertIn('尚未配置', str(ui.info.call_args_list))
        self.assertNotIn('private-invalid', str(ui.info.call_args_list))

    def test_read_failure_is_safe_and_does_not_echo_contents(self):
        ui = Mock()
        with patch.object(self.module, 'read_config', side_effect=ValueError('private-content')):
            self.module.show_buddy_models(ui)
        self.assertIn('无法读取', str(ui.info.call_args_list))
        self.assertNotIn('private-content', str(ui.info.call_args_list))
