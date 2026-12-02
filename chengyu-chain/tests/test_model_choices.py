"""配置向导优先复用已有连接与模型，其他候选按需查询。"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from test_configuration import UI
from chengyu_game.configuration import DEFAULTS, ConfigError, ConfigureCancelled, configure, save_config


class ModelChoiceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.buddy = self.root / 'buddy'
        self.path = self.root / 'game/config.yaml'
        self.host = 'workspace-test.cn-beijing.maas.aliyuncs.com'
        catalog = patch('chengyu_game.catalog.list_models', side_effect=AssertionError('不应获取云端目录'))
        self.catalog = catalog.start()
        self.addCleanup(catalog.stop)
        voices = patch('chengyu_game.voices.list_voices', side_effect=AssertionError('不应获取音色'))
        self.voices = voices.start()
        self.addCleanup(voices.stop)

    def buddy_config(self, models=None):
        cfg = self.buddy / 'cfg'
        cfg.mkdir(parents=True)
        models = models if models is not None else dict(DEFAULTS['models'], llm='qwen3.8-max')
        app = {role: {'model': 'qianwen:' + model} for role, model in models.items()}
        if 'tts' in app:
            app['tts']['tts_voice'] = 'buddy-custom-voice'
        (cfg / 'config.yaml').write_text(yaml.safe_dump(app))
        (cfg / 'providers.yaml').write_text(yaml.safe_dump({'qianwen': {
            'api_host': self.host, 'api_key': 'buddy-test-key'}}))

    def test_new_buddy_model_keeps_host_key_and_uses_short_menus(self):
        self.buddy_config()
        ui = UI(answers={'API Key': 'manual-test-key'})
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(next(p[1] for p in ui.prompts if 'API Host' in p[0]), self.host)
        self.assertEqual(result['api_key'], 'buddy-test-key')
        self.assertEqual(result['models']['llm'], 'qwen3.8-max')
        for role in ('ASR', 'LLM', 'TTS'):
            choices = next(m[1] for m in ui.menus if m[0] == role + ' 模型')
            self.assertEqual(len(choices), 2)
            self.assertEqual(choices[-1], '选择其他')

    def test_reentering_buddy_host_does_not_report_a_change(self):
        self.buddy_config()
        ui = UI(answers={'千问北京地域 API Host': self.host, 'API Key': 'manual-test-key'})
        result = configure(ui, self.path, self.buddy)
        self.assertFalse(any('地址已改变' in text for text in ui.messages))
        self.assertEqual(result['api_key'], 'buddy-test-key')

    def cloud(self):
        self.catalog.side_effect = None
        self.catalog.return_value = {role: ['cloud-' + role] for role in ('asr', 'llm', 'tts')}
        self.voices.side_effect = None
        self.voices.return_value = {'cloud-voice': '新音色'}

    def test_partial_buddy_uses_existing_asr_and_fetches_missing_roles(self):
        self.buddy_config(models={'asr': 'qwen3-asr-flash-2030-01-01'})
        self.cloud()
        ui = UI()
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(result['models'], {'asr': 'qwen3-asr-flash-2030-01-01', 'llm': 'cloud-llm', 'tts': 'cloud-tts'})
        self.assertEqual(result['api_host'], self.host)
        self.assertEqual(result['api_key'], 'buddy-test-key')
        self.catalog.assert_called_once()
        self.voices.assert_called_once_with('cloud-tts')

    def test_other_fetches_once_and_keeps_unmodified_roles(self):
        self.buddy_config()
        self.cloud()
        ui = UI(answers={'ASR 模型': 1, 'LLM 模型': 1})
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(result['models']['asr'], 'cloud-asr')
        self.assertEqual(result['models']['llm'], 'cloud-llm')
        self.assertEqual(result['models']['tts'], DEFAULTS['models']['tts'])
        self.assertEqual(result['voice'], 'buddy-custom-voice')
        self.catalog.assert_called_once()
        self.voices.assert_not_called()

    def test_changed_tts_does_not_inherit_old_voice(self):
        self.buddy_config()
        self.cloud()
        result = configure(UI(answers={'TTS 模型': 1}), self.path, self.buddy)
        self.assertEqual(result['models']['tts'], 'cloud-tts')
        self.assertEqual(result['voice'], 'cloud-voice')
        self.voices.assert_called_once_with('cloud-tts')

    def test_saved_and_buddy_models_are_both_offered_without_duplicates(self):
        self.buddy_config()
        config = dict(deepcopy(DEFAULTS), api_host=self.host, api_key='buddy-test-key')
        save_config(self.path, config)
        ui = UI(answers={'LLM 模型': 1})
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(result['models']['llm'], 'qwen3.8-max')
        self.assertEqual(len(next(m[1] for m in ui.menus if m[0] == 'LLM 模型')), 3)
        self.assertEqual(len(next(m[1] for m in ui.menus if m[0] == 'ASR 模型')), 2)

    def test_empty_key_example_does_not_hide_buddy_connection_or_other_settings(self):
        self.buddy_config()
        self.path.parent.mkdir()
        self.path.write_text(yaml.safe_dump(dict(DEFAULTS, celebration={'enabled': False})))
        result = configure(UI(), self.path, self.buddy)
        self.assertEqual(result['api_host'], self.host)
        self.assertEqual(result['api_key'], 'buddy-test-key')
        self.assertEqual(result['celebration'], {'enabled': False})

    def test_changed_host_requires_key_and_fetches_fresh_models(self):
        self.buddy_config()
        self.cloud()
        ui = UI(answers={'千问北京地域 API Host': 'another.cn-beijing.maas.aliyuncs.com', 'API Key': 'new-key'})
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(next(p[1] for p in ui.prompts if p[0] == 'API Key'), '')
        self.assertEqual(result['models']['asr'], 'cloud-asr')
        self.assertEqual(self.catalog.call_args.args[0]['api_key'], 'new-key')

    def test_failed_lookup_can_cancel_without_changing_saved_config(self):
        self.buddy_config()
        config = dict(deepcopy(DEFAULTS), api_host=self.host, api_key='buddy-test-key')
        save_config(self.path, config)
        before = self.path.read_bytes()
        self.catalog.side_effect = ConfigError('目录获取失败')
        with self.assertRaises(ConfigureCancelled):
            configure(UI(answers={'ASR 模型': 1, '模型目录获取失败': 1}), self.path, self.buddy)
        self.assertEqual(self.path.read_bytes(), before)

    def test_equivalent_host_keeps_existing_key(self):
        self.buddy_config(models=DEFAULTS['models'])
        ui = UI(answers={'千问北京地域 API Host': 'https://' + self.host.upper() + '/',
                         'API Key': 'manual-test-key'})
        result = configure(ui, self.path, self.buddy)
        self.assertEqual(result['api_host'], self.host)
        self.assertEqual(result['api_key'], 'buddy-test-key')
        self.assertFalse(any('地址已改变' in text for text in ui.messages))
