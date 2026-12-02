"""模型菜单完全由 Host/Key 对应的云端目录生成。"""
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch

from chengyu_game.configuration import ConfigError


class ModelCatalogTests(unittest.TestCase):
    def settings(self, host='demo.cn-beijing.maas.aliyuncs.com'):
        return {'api_host': host, 'api_key': 'test-secret'}

    def response(self, models, total=None):
        return io.BytesIO(json.dumps({'success': True, 'output': {
            'total': len(models) if total is None else total, 'models': models}}).encode())

    def test_pagination_groups_models_for_supported_protocols(self):
        from chengyu_game.catalog import list_models
        opener = Mock()
        opener.open.side_effect = [
            self.response([{'model': 'qwen-audio-future-asr-flash', 'capabilities': ['ASR']}], 3),
            self.response([{'model': 'chat-new', 'capabilities': ['TG'], 'features': ['function-calling']},
                           {'model': 'cosyvoice-future', 'capabilities': ['TTS']}], 3)]
        with patch('urllib.request.build_opener', return_value=opener):
            self.assertEqual(list_models(self.settings()), {
                'asr': ['qwen-audio-future-asr-flash'], 'llm': ['chat-new'], 'tts': ['cosyvoice-future']})
        request = opener.open.call_args_list[1].args[0]
        self.assertIn('page_no=2', request.full_url)
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-secret')

    def test_shared_host_is_queried_using_supplied_credentials(self):
        from chengyu_game.catalog import list_models
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = self.response([])
            self.assertEqual(list_models(self.settings('dashscope.aliyuncs.com')), {'asr': [], 'llm': [], 'tts': []})
        self.assertTrue(build.return_value.open.call_args.args[0].full_url.startswith(
            'https://dashscope.aliyuncs.com/api/v1/models?'))

    def test_invalid_or_incomplete_response_is_not_an_empty_catalog(self):
        from chengyu_game.catalog import list_models
        for payload in ({'success': False}, {'success': True, 'output': {'total': 3, 'models': []}},
                        {'success': True, 'output': {'total': 1, 'models': [{'model': '\x1b[31m', 'capabilities': ['ASR']}]}}):
            with self.subTest(payload=payload), patch('urllib.request.build_opener') as build:
                build.return_value.open.return_value = io.BytesIO(json.dumps(payload).encode())
                with self.assertRaises(ConfigError):
                    list_models(self.settings())

    def test_overlapping_pages_are_rejected(self):
        from chengyu_game.catalog import list_models
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = [
                self.response([{'model': 'same', 'capabilities': ['ASR']}], 2),
                self.response([{'model': 'same', 'capabilities': ['ASR']}], 2)]
            with self.assertRaisesRegex(ConfigError, '分页不完整'):
                list_models(self.settings())

    def test_errors_do_not_echo_keys_and_invalid_hosts_are_not_queried(self):
        from chengyu_game.catalog import list_models
        with patch('urllib.request.build_opener') as build:
            with self.assertRaises(ConfigError):
                list_models(self.settings('invalid.example'))
            build.assert_not_called()
            for error in (urllib.error.URLError('private-key'),
                          urllib.error.HTTPError('https://private-key', 403, 'private-key', {}, None)):
                build.return_value.open.side_effect = error
                with self.assertRaises(ConfigError) as caught:
                    list_models(self.settings())
                self.assertNotIn('private-key', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
