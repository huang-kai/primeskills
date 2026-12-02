"""独立技能必须继续读取旧安装的数据目录和环境变量。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BrandMigrationTests(unittest.TestCase):
    def test_existing_home_and_environment_precedence_without_framework(self):
        code = """import importlib, os
from pathlib import Path
module = importlib.import_module(MODULE)
old = Path.home() / '.primebuddy'
old.mkdir()
assert EXPR == old
os.environ['PRIMEBUDDY_HOME'] = str(Path.home() / 'custom-old')
assert EXPR == Path.home() / 'custom-old'
os.environ['BOTBUDDY_HOME'] = str(Path.home() / 'custom-new')
assert EXPR == Path.home() / 'custom-new'
""".replace('MODULE', repr('support')).replace('EXPR', 'module.buddy_home()')
        with tempfile.TemporaryDirectory() as temporary:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('BOTBUDDY_', 'PRIMEBUDDY_'))}
            env.update(HOME=temporary, PYTHONPATH=str(ROOT / 'src'))
            result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_old_skill_paths_and_new_precedence_override_default_home(self):
        code = '''import importlib, os
from pathlib import Path
module = importlib.import_module('support')
root = Path.home()
(root / '.primebuddy').mkdir()
(root / '.botbuddy').mkdir()
os.environ['PRIMEBUDDY_SKILL_DATA'] = str(root / 'old-data')
os.environ['PRIMEBUDDY_SKILL_CONFIG'] = str(root / 'old.yaml')
assert module.skill_data() == root / 'old-data'
assert module.config_path(root / 'old-data') == root / 'old.yaml'
os.environ['BOTBUDDY_SKILL_DATA'] = str(root / 'new-data')
os.environ['BOTBUDDY_SKILL_CONFIG'] = str(root / 'new.yaml')
assert module.skill_data() == root / 'new-data'
assert module.config_path(root / 'new-data') == root / 'new.yaml'
'''
        with tempfile.TemporaryDirectory() as temporary:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('BOTBUDDY_', 'PRIMEBUDDY_', 'DIANGETAI_', 'YEELIGHT_'))}
            env.update(HOME=temporary, PYTHONPATH=str(ROOT / 'src'))
            result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
