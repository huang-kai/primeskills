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
""".replace('MODULE', repr('chengyu_game.configuration')).replace('EXPR', 'module.default_buddy_home()')
        with tempfile.TemporaryDirectory() as temporary:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('BOTBUDDY_', 'PRIMEBUDDY_'))}
            env.update(HOME=temporary, PYTHONPATH=str(ROOT / 'src'))
            result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
