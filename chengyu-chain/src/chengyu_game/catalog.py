"""百炼模型目录；平台上架不等于账号授权或成语接龙协议兼容。"""
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .configuration import ConfigError, validate_connection

from .protocols import MODEL_ID, accepts_speech

CAPABILITIES = {'asr': ('ASR', 'Realtime-ASR'), 'llm': ('TG',),
                'tts': ('TTS', 'Realtime-Text-to-Speech')}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ConfigError('云接口发生重定向，未继续访问。')


def list_models(settings):
    validate_connection(settings)
    try:
        return _list_models(settings)
    except ConfigError:
        raise
    except urllib.error.HTTPError as error:
        raise ConfigError(f'云端目录查询失败（HTTP {error.code}），请核对 Host、Key 与权限。') from None
    except (OSError, ValueError, http.client.HTTPException):
        raise ConfigError('云端目录查询失败，请核对网络和 Host 后重试。') from None


def _list_models(config):
    host = config['api_host']
    opener = urllib.request.build_opener(NoRedirect)
    models = {role: [] for role in CAPABILITIES}
    seen, received = set(), 0
    total = None
    deadline = time.monotonic() + 30
    for page in range(1, 21):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConfigError('云端目录查询超时，请重试。')
        query = urllib.parse.urlencode({
            'page_no': page, 'page_size': 100, 'service_site': 'asia-pacific-china',
            'inference_providers': 'aliyun-bailian',
            'capabilities': [value for values in CAPABILITIES.values() for value in values]}, doseq=True)
        request = urllib.request.Request('https://' + host + '/api/v1/models?' + query,
                                        headers={'Authorization': 'Bearer ' + config['api_key']})
        with opener.open(request, timeout=min(10, remaining)) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ConfigError('云端目录响应过大，请重试。')
        result = json.loads(raw)
        output = result.get('output') if isinstance(result, dict) else None
        if (not isinstance(output, dict) or result.get('success') is not True
                or type(output.get('total')) is not int or output['total'] < 0
                or not isinstance(output.get('models'), list)):
            raise ConfigError('云端目录格式异常，请重试。')
        if total is None:
            total = output['total']
        if total != output['total'] or received + len(output['models']) > total:
            break
        entries = output['models']
        for entry in entries:
            if (not isinstance(entry, dict) or not isinstance(entry.get('model'), str)
                    or not re.fullmatch(MODEL_ID, entry['model'])
                    or not isinstance(entry.get('capabilities'), list)
                    or any(not isinstance(value, str) for value in entry['capabilities'])):
                raise ConfigError('云端模型记录异常，请重试。')
            name = entry['model']
            caps = entry['capabilities']
            for role in ('asr', 'tts'):
                if accepts_speech(role, name, caps):
                    models[role].append(name)
            if 'TG' in caps:
                models['llm'].append(name)
        names = {entry['model'] for entry in entries}
        if len(names) != len(entries) or names & seen:
            break
        received += len(entries)
        if received == total:
            return models
        if not entries:
            break
        seen.update(names)
    raise ConfigError('云端目录分页不完整，请重试。')
