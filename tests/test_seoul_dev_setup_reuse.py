import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'templates/seoul-dev' if (ROOT/'templates/seoul-dev/dev').exists() else ROOT

@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('flock') and shutil.which('git'),
                     'requires Linux flock and git')
class SetupReuseTest(unittest.TestCase):
    def test_current_digest_reinstalls_and_missing_used_cache_is_created_once(self):
        with tempfile.TemporaryDirectory() as raw:
            d=Path(raw);work=d/'work';work.mkdir();bindir=d/'bin';bindir.mkdir();(work/'docker').mkdir()
            for name in ('dev','dev-host-mounts'):shutil.copy2(SOURCE/name,work/name)
            (work/'dev-network').write_text('print("10.213.0.0/26")\n')
            (work/'dev-mount-guard').write_text('raise SystemExit(99)\n')
            (work/'compose.dev.yaml').write_text('services: {}\n')
            (work/'docker/dev-setup.sh').write_text('#!/bin/sh\nexit 0\n')
            (work/'node_modules').mkdir()
            (work/'app/node_modules').mkdir(parents=True)
            (work/'app/node_modules/.package-lock.json').touch()
            subprocess.run(['git','init','-q',str(work)],check=True)
            fake=bindir/'docker';fake.write_text('''#!/bin/sh
case "$1 $2" in
  "image inspect") exit 0 ;;
  "info --format") echo '["name=rootless"]' ;;
  "volume inspect") test -f "$FAKE_CACHE/$3" ;;
  "volume create") touch "$FAKE_CACHE/seoul-cache-npm"; printf '%s\\n' "$*" >> "$FAKE_CACHE_LOG" ;;
  "inspect "*) case "$*" in *Config.Image*) echo "$SEOUL_DEV_IMAGE true" ;; *) echo HASH ;; esac ;;
  "compose "*) case " $* " in
      *" config --volumes "*) echo seoul-cache-npm ;;
      *" config --hash dev "*) echo 'dev HASH' ;;
      *" ps -q dev "*) echo container-id ;;
      *" exec "*) echo setup >> "$FAKE_SETUPS"; test -z "$FAIL_SETUP" ;;
      *) exit 97 ;;
    esac ;;
  *) exit 96 ;;
esac
''');fake.chmod(0o755)
            cache=d/'cache';cache.mkdir();env=dict(os.environ,PATH=str(bindir)+':'+os.environ['PATH'],HOME=str(d/'home'),XDG_STATE_HOME=str(d/'state'),FAKE_CACHE=str(cache),FAKE_CACHE_LOG=str(d/'cache-log'),FAKE_SETUPS=str(d/'setups'))
            for value in ('A','B','A','A'):
                (work/'Dockerfile.dev').write_text('FROM '+value+'\n')
                (work/'docker/dev.Dockerfile').write_text('FROM '+value+'\n')
                p=subprocess.run(['./dev','setup'],cwd=work,env=env,capture_output=True,text=True,timeout=20)
                self.assertEqual(p.returncode,0,p.stderr)
            for value, env_override, expected_status in (
                ("B", dict(env, FAIL_SETUP="1"), 1), ("A", env, 0),
            ):
                (work / "Dockerfile.dev").write_text(f"FROM {value}\n")
                (work / "docker/dev.Dockerfile").write_text(f"FROM {value}\n")
                proc = subprocess.run(
                    ["./dev", "setup"], cwd=work, env=env_override,
                    capture_output=True, text=True, timeout=20,
                )
                self.assertEqual(proc.returncode, expected_status, proc.stderr)
            self.assertEqual((d/'setups').read_text().splitlines(), ['setup'] * 5)
            lines=(d/'cache-log').read_text().splitlines()
            self.assertEqual(lines,['volume create --label com.corthex.seoul-dev-cache=1 seoul-cache-npm'])
            self.assertEqual(sorted(p.name for p in cache.iterdir()),['seoul-cache-npm'])

if __name__=='__main__':unittest.main()
