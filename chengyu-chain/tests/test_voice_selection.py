"""音色选择须跟随 TTS 模型，显式选择后才保存。"""
import io
import urllib.error
import unittest
from unittest.mock import Mock, patch

from chengyu_game.configuration import ConfigError


PAGE = '<script>"<h3>qwen-audio-3.1-tts-plus</h3><tr><td>voice 参数: injected</td></tr>"</script>\n<h2>系统音色</h2><h3>qwen-audio-3.1-tts-plus<span></span></h3>\n<table><tr><td><strong>名称</strong>: 龙安灵心<p>voice 参数: <code>longanlingxin_v3.1</code></p></td></tr>\n<tr><td>名称: 许南川<p>voice 参数: <code>xunanchuan_v3.1</code></p></td></tr>\n<tr><td>名称: 新音色<p>voice 参数: <code>brand-new-cloud-voice</code></p></td></tr></table>\n<h3>qwen-audio-3.0-tts-plus</h3><table><tr><td>名称：旧音色voice参数：longanlingxin特质：温暖</td></tr></table>\n<h2>基础音色</h2><table><tr><td>名称：不能混入voice参数：unrelated</td></tr></table>'


class VoiceSelectionTests(unittest.TestCase):
    def setUp(self):
        opener = patch('chengyu_game.voices.urllib.request.build_opener')
        self.opener = opener.start().return_value
        self.opener.open.side_effect = lambda *args, **kwargs: io.BytesIO(PAGE.encode())
        self.addCleanup(opener.stop)

    def test_live_document_fetches_new_voice_without_bundled_catalog(self):
        from chengyu_game.voices import list_voices
        voices = list_voices('qwen-audio-3.1-tts-plus')
        self.assertEqual(list(voices), ['longanlingxin_v3.1', 'xunanchuan_v3.1', 'brand-new-cloud-voice'])
        request = self.opener.open.call_args.args[0]
        self.assertIsNone(request.get_header('Authorization'))
        self.assertTrue(request.full_url.startswith('https://help.aliyun.com/'))

    def test_empty_or_changed_document_is_not_a_successful_empty_list(self):
        from chengyu_game.voices import list_voices
        from chengyu_game.configuration import ConfigError
        for html in ('<html>error</html>', '<h3>qwen-audio-3.1-tts-plus</h3><table><tr><td>voice 参数: !!!</td></tr></table>'):
            with self.subTest(html=html):
                self.opener.open.side_effect = lambda *args, **kwargs: io.BytesIO(html.encode())
                with self.assertRaises(ConfigError):
                    list_voices('qwen-audio-3.1-tts-plus')

    def test_new_model_heading_requires_no_code_catalog_change(self):
        from chengyu_game.voices import parse_voices
        voices = parse_voices(PAGE.replace('qwen-audio-3.1-tts-plus', 'qwen-audio-future-tts'), 'qwen-audio-future-tts')
        self.assertIn('brand-new-cloud-voice', voices)
        self.assertNotIn('longanlingxin', voices)

    def test_failed_fetch_can_cancel_configuration(self):
        from chengyu_game.voices import configure_voice
        from chengyu_game.configuration import ConfigError
        self.opener.open.side_effect = TimeoutError()
        ui = Mock()
        ui.choose.return_value = 2
        with self.assertRaisesRegex(ConfigError, '已取消配置'):
            configure_voice(ui, 'qwen-audio-3.1-tts-plus')
        ui.ask.assert_not_called()
        self.assertEqual(self.opener.open.call_count, 1)

    def test_oversized_document_is_rejected(self):
        from chengyu_game.voices import list_voices
        from chengyu_game.configuration import ConfigError
        self.opener.open.side_effect = lambda *args, **kwargs: io.BytesIO(b'x' * (2 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ConfigError, '读取上限'):
            list_voices('qwen-audio-3.1-tts-plus')

    def test_failed_fetch_can_retry_without_static_fallback(self):
        from chengyu_game.voices import configure_voice
        self.opener.open.side_effect = [urllib.error.URLError('private upstream error'), io.BytesIO(PAGE.encode())]
        ui = Mock()
        ui.choose.side_effect = [0, 2]
        self.assertEqual(configure_voice(ui, 'qwen-audio-3.1-tts-plus'), 'brand-new-cloud-voice')
        self.assertEqual(self.opener.open.call_count, 2)
        self.assertNotIn('private upstream error', str(ui.info.call_args_list))

    def test_31_plus_offers_compatible_system_voices(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.return_value = 1
        self.assertEqual(configure_voice(ui, 'qwen-audio-3.1-tts-plus'), 'xunanchuan_v3.1')
        labels = ui.choose.call_args.args[1]
        self.assertTrue(any('龙安灵心' in label for label in labels))
        self.assertTrue(any('longanlingxin_v3.1' in label for label in labels))
        self.assertFalse(any('（longanlingxin）' in label for label in labels))
        ui.ask.assert_not_called()

    def test_current_system_voice_is_default(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.return_value = 1
        configure_voice(ui, 'qwen-audio-3.1-tts-plus', 'xunanchuan_v3.1')
        self.assertEqual(ui.choose.call_args.kwargs['default'], 1)

    def test_manual_input_validates_id_without_static_voice_rules(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.side_effect = lambda label, choices, default: len(choices) - 1
        ui.ask.side_effect = ['bad\tvoice', 'private-custom-voice']
        self.assertEqual(configure_voice(ui, 'qwen-audio-3.1-tts-plus'), 'private-custom-voice')
        self.assertEqual(ui.ask.call_count, 2)
        self.assertIn('音色 ID', str(ui.info.call_args_list))

    def test_same_model_custom_voice_can_be_kept_explicitly(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.side_effect = lambda label, choices, default: len(choices) - 1
        ui.ask.return_value = 'custom-enrolled-voice'
        self.assertEqual(configure_voice(ui, 'qwen-audio-3.1-tts-plus', 'custom-enrolled-voice'), 'custom-enrolled-voice')
        self.assertEqual(ui.ask.call_args.args[1], 'custom-enrolled-voice')

    def test_previous_wrong_version_voice_is_not_offered(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.side_effect = lambda label, choices, default: default
        self.assertEqual(configure_voice(ui, 'qwen-audio-3.1-tts-plus', 'longanlingxin'), 'longanlingxin_v3.1')
        self.assertIn('未在本次列表中', str(ui.info.call_args_list))

    def test_unknown_model_requires_manual_input_without_default_voice(self):
        from chengyu_game.voices import configure_voice
        ui = Mock()
        ui.choose.return_value = 1
        ui.ask.return_value = 'model-specific-voice'
        self.assertEqual(configure_voice(ui, 'future-tts'), 'model-specific-voice')
        self.assertEqual(ui.ask.call_args.args[1], '')


if __name__ == '__main__':
    unittest.main()
