"""向导只展示宿主的语音模型，不复制连接或密钥。"""
import re

from ..support import SetupError, buddy_home, read_config


def show_buddy_models(ui):
    ui.info('语音点歌共用 BotBuddy 的 ASR、LLM、TTS；点歌台无需重复填写 Host 和 Key。')
    try:
        config = read_config(buddy_home() / 'cfg/config.yaml')
    except (SetupError, ValueError, OSError):
        ui.info('暂时无法读取 BotBuddy 模型配置；可运行 botbuddy onboard 查看或修改。')
        return
    for role in ('asr', 'llm', 'tts'):
        options = config.get(role, {})
        model = options.get('model') if isinstance(options, dict) else options
        valid = isinstance(model, str) and re.fullmatch(r'[A-Za-z0-9_-]+:(?=.{1,200}\Z)[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)?', model)
        ui.info(role.upper() + '：' + (model if valid else '尚未配置'))
    ui.info('更换语音模型请运行 botbuddy onboard；独立命令指定歌曲不需要模型配置。')
