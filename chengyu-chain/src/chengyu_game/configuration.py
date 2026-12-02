"""游戏自己的模型配置；只有安装向导允许只读导入 Buddy 默认值。"""
from copy import deepcopy
import math
import os
from pathlib import Path
import re
import tempfile

import yaml

from .protocols import MODEL_ID, VOICE_ID, speech_protocol
from .speech import CONFIGURABLE_SPEECH, SpeechError, validate_speech


class ConfigError(ValueError):
    pass


class ReselectTts(ConfigError):
    pass


class ConfigureCancelled(ConfigError):
    pass


ROLES = ('asr', 'llm', 'tts')
DEFAULTS = {'provider': 'qianwen', 'api_host': 'dashscope.aliyuncs.com', 'api_key': '',
            'models': {'asr': 'qwen3-asr-flash', 'llm': 'qwen-plus', 'tts': 'qwen-audio-3.0-tts-plus'},
            'voice': 'longanlingxin', 'timeout_seconds': 30, 'speech': dict(CONFIGURABLE_SPEECH)}


class ConfigLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for key, value in self.construct_pairs(node, deep=deep):
            if not isinstance(key, str) or key in result:
                raise ConfigError('配置键须为唯一文本。')
            result[key] = value
        return result


def normalize_host(host):
    if not isinstance(host, str):
        raise ConfigError('API Host 须为域名文本。')
    return host.strip().lower().removeprefix('https://').rstrip('/')


def validate_connection(config, *, require_key=True):
    host = config.get('api_host')
    if not isinstance(host, str) or (host != 'dashscope.aliyuncs.com' and not re.fullmatch(
            r'[a-zA-Z0-9][a-zA-Z0-9-]{0,62}\.cn-beijing\.maas\.aliyuncs\.com', host)):
        raise ConfigError('API Host 仅支持北京地域官方域名或业务空间域名，不含协议和路径。')
    key = config.get('api_key', '')
    if (not isinstance(key, str) or len(key) > 4096 or any(c.isspace() for c in key)
            or any(ord(c) < 32 or ord(c) > 126 for c in key) or require_key and not key):
        raise ConfigError('请配置游戏自己的有效 API Key。')


def validate_config(config, *, require_key=True):
    if not isinstance(config, dict) or config.get('provider') != 'qianwen':
        raise ConfigError('首版仅支持 qianwen provider。')
    validate_connection(config, require_key=require_key)
    models = config.get('models')
    if not isinstance(models, dict) or any(not isinstance(models.get(role), str)
            or not re.fullmatch(MODEL_ID, models[role]) for role in ROLES):
        raise ConfigError('请为 ASR、LLM、TTS 选择有效的模型名称。')
    voice = config.get('voice')
    if not isinstance(voice, str) or not re.fullmatch(VOICE_ID, voice):
        raise ConfigError('TTS 音色标识无效。')
    timeout = config.get('timeout_seconds', 30)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 1 <= timeout <= 60:
        raise ConfigError('模型调用超时须为 1 至 60 秒。')
    try:
        validate_speech(config.get('speech'))
    except SpeechError as error:
        raise ConfigError(str(error)) from None
    return deepcopy(config)


def _read_yaml(path):
    path = Path(path)
    try:
        if path.is_symlink() or path.stat().st_size > 128 * 1024:
            raise ConfigError('配置文件类型或大小不符合要求。')
        with path.open(encoding='utf-8') as source:
            result = yaml.load(source, Loader=ConfigLoader)
    except (OSError, yaml.YAMLError, UnicodeError):
        raise ConfigError('无法读取配置文件，请重新配置。') from None
    if not isinstance(result, dict):
        raise ConfigError('配置文件须为键值对象。')
    return result


def load_config(path):
    """只读取指定的游戏配置；不读取 Buddy 或环境变量中的密钥。"""
    return validate_config(_read_yaml(path))


def save_config(path, config):
    config = validate_config(config)
    path = Path(path)
    if path.is_symlink():
        raise ConfigError('不覆盖链接指向的配置。')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.chengyu-config-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            os.fchmod(output.fileno(), 0o600)
            yaml.safe_dump(config, output, allow_unicode=True, sort_keys=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _buddy_defaults(home):
    """连接与各能力分别读取；缺少某个模型不丢弃其他配置。"""
    try:
        providers = _read_yaml(Path(home) / 'cfg/providers.yaml')
        settings = providers.get('qianwen', {})
        result = {'provider': 'qianwen', 'api_host': normalize_host(settings.get('api_host', '')),
                  'api_key': settings.get('api_key', ''), 'models': {}, 'voice': ''}
        validate_connection(result)
    except (ConfigError, AttributeError, TypeError):
        return None
    try:
        app = _read_yaml(Path(home) / 'cfg/config.yaml')
        for role in ROLES:
            options = app.get(role, {})
            reference = options if isinstance(options, str) else options.get('model', '') if isinstance(options, dict) else ''
            if isinstance(reference, str) and reference.startswith('qianwen:'):
                model = reference[len('qianwen:'):]
                if re.fullmatch(MODEL_ID, model):
                    result['models'][role] = model
        if isinstance(app.get('tts'), dict):
            voice = app['tts'].get('tts_voice', '')
            if isinstance(voice, str) and re.fullmatch(VOICE_ID, voice):
                result['voice'] = voice
    except ConfigError:
        pass
    return result


def _choose_existing(ui, label, candidates):
    values, labels = [], []
    for source, value in candidates:
        if value and value not in values:
            values.append(value)
            labels.append(source + '：' + value)
    if not values:
        return None
    labels.append('选择其他')
    index = ui.choose(label, labels, default=0)
    if type(index) is not int or not 0 <= index < len(labels):
        raise ConfigError('选项无效。')
    return values[index] if index < len(values) else None


def _discover_models(ui, settings):
    from .catalog import list_models
    ui.info('正在查询当前可用的模型…')
    while True:
        try:
            return list_models(settings)
        except ConfigError as error:
            ui.info(str(error))
            if ui.choose('模型目录获取失败', ['重新获取', '取消配置']) != 0:
                raise ConfigureCancelled('已取消配置，原有设置未改变。') from None


def default_buddy_home():
    explicit = os.environ.get('BOTBUDDY_HOME', os.environ.get('PRIMEBUDDY_HOME'))
    if explicit is not None:
        return Path(explicit).expanduser()
    current, legacy = Path.home() / '.botbuddy', Path.home() / '.primebuddy'
    if current.exists() and legacy.exists() and current.resolve() != legacy.resolve():
        raise ConfigError('同时存在 ~/.botbuddy 和 ~/.primebuddy，请设置 BOTBUDDY_HOME 明确选择。')
    return legacy if legacy.exists() else current


def configure(ui, path, buddy_home=None):
    """所有交互完成并确认后一次保存；取消不改变已有配置。"""
    path = Path(path)
    ui.header('成语接龙 · 配置引导', '方向键选择，回车确认；Ctrl+C 取消且不保存本次修改')
    buddy = _buddy_defaults(buddy_home or default_buddy_home())
    saved = validate_config(_read_yaml(path), require_key=False) if path.exists() else None
    sources = [('游戏已配置', saved), ('BotBuddy 已配置', buddy)]
    current = next((value for _, value in sources if value and value.get('api_key')), None)
    if current is not None:
        ui.info('使用成语接龙已保存的连接。' if current is saved else '已读取 BotBuddy 的连接信息，回车可沿用。')
        current = deepcopy(current)
    else:
        ui.info('未找到已配置的连接，请填写游戏自己的模型服务。')
        current = dict(deepcopy(DEFAULTS), models={}, voice='')
    try:
        ui.header('1 / 3 · 模型服务')
        selected = ui.choose('云 provider', ['qianwen'], default=0)
        if type(selected) is not int or selected != 0:
            raise ConfigError('首版仅支持 qianwen provider。')
        result = {**deepcopy(DEFAULTS), **deepcopy(saved or {}), 'models': {}}
        result['speech'] = dict(CONFIGURABLE_SPEECH, **(result.get('speech') or {}))
        result['api_host'] = normalize_host(ui.ask('千问北京地域 API Host', normalize_host(current['api_host'])))
        previous_key = next((value['api_key'] for _, value in sources if value and value.get('api_key')
                             and normalize_host(value['api_host']) == result['api_host']), '')
        if not previous_key and result['api_host'] != normalize_host(current['api_host']):
            ui.info('服务地址已改变，请重新填写与该地址匹配的 API Key。')
        label = 'API Key（已配置）' if previous_key else 'API Key'
        result['api_key'] = ui.ask(label, previous_key, secret=True).strip()
        validate_connection(result)
        matching = [(source, value) for source, value in sources if value
                    and normalize_host(value['api_host']) == result['api_host'] and value['api_key'] == result['api_key']]
        ui.header('2 / 3 · 模型与声音', '优先使用已配置选项；选择其他时实时获取列表')
        cloud = None
        for role in ROLES:
            while True:
                model = _choose_existing(ui, role.upper() + ' 模型',
                                         [(source, value['models'].get(role)) for source, value in matching
                                          if role == 'llm' or speech_protocol(role, value['models'].get(role, ''))])
                if model is None:
                    if cloud is None:
                        cloud = _discover_models(ui, result)
                    choices = cloud.get(role, [])
                    if not choices:
                        raise ConfigError('云端未返回 ' + role.upper() + ' 模型，请核对 Host、Key 和地域。')
                    index = ui.choose(role.upper() + ' 可选模型', choices, default=0)
                    if type(index) is not int or not 0 <= index < len(choices):
                        raise ConfigError('模型选项无效。')
                    model = choices[index]
                result['models'][role] = model
                if role != 'tts':
                    break
                result['voice'] = _choose_existing(ui, 'TTS 音色', [(source, value.get('voice'))
                    for source, value in matching if value['models'].get('tts') == model])
                if result['voice'] is None:
                    from .voices import configure_voice
                    try:
                        result['voice'] = configure_voice(ui, model, settings=result)
                    except ReselectTts:
                        continue
                break
        validate_config(result)
        ui.header('3 / 3 · 确认保存')
        ui.info('模型：' + ' / '.join(result['models'][role] for role in ROLES))
        ui.info('声音：' + result['voice'])
        ui.info('将使用上述模型和音色。')
        if not ui.confirm('保存成语接龙设置？'):
            raise ConfigureCancelled('已取消配置，原有设置未改变。')
        save_config(path, result)
    except (KeyboardInterrupt, EOFError):
        raise ConfigureCancelled('已取消配置，原有设置未改变。') from None
    ui.info('成语接龙设置已保存；可使用模型检查确认连接。')
    return result
