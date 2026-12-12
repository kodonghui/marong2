import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'templates/seoul-dev' if (ROOT/'templates/seoul-dev/dev').exists() else ROOT

@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("flock") and shutil.which("git"),
                     "requires Linux flock and git")
class ConcurrentRunsTest(unittest.TestCase):
    def test_matching_running_container_allows_overlapping_runs(self):
        with tempfile.TemporaryDirectory() as raw:
            d=Path(raw); work=d/'work'; work.mkdir(); bindir=d/'bin'; bindir.mkdir()
            shutil.copy2(SOURCE/'dev', work/'dev')
            shutil.copy2(SOURCE/'dev-host-mounts', work/'dev-host-mounts')
            (work/'Dockerfile.dev').write_text('FROM fixture\n')
            (work/'docker').mkdir()
            (work/'docker/dev.Dockerfile').write_text('FROM fixture\n')
            (work/'compose.dev.yaml').write_text('services: {}\n')
            (work/'dev-network').write_text('print("10.213.0.0/26")\n')
            (work/'dev-mount-guard').write_text('raise SystemExit(99)\n')
            subprocess.run(['git','init','-q',str(work)],check=True)
            docker=bindir/'docker'
            docker.write_text('''#!/bin/sh
case "$1 $2" in
  "image inspect") exit 0 ;;
  "info --format") echo '["name=rootless"]' ;;
  "inspect --format") exit 98 ;;
  "inspect "*) case "$*" in *Config.Image*) echo "$SEOUL_DEV_IMAGE true" ;; *) echo HASH ;; esac ;;
  "compose "*) case " $* " in
      *" config --hash dev "*) echo "dev ${FAKE_CONFIG_HASH:-HASH}" ;;
      *" config --volumes "*) : ;;
      *" ps -q dev "*) echo container-id ;;
      *" exec "*" one "*) touch "$FAKE_FIRST"; sleep 4 ;;
      *" exec "*" two "*) test ! -f "$FAKE_FIRST_DONE"; touch "$FAKE_SECOND" ;;
      *) exit 97 ;;
    esac ;;
  *) exit 96 ;;
esac
case " $* " in *" exec "*" one "*) touch "$FAKE_FIRST_DONE" ;; esac
''')
            docker.chmod(0o755)
            env=dict(os.environ,PATH=str(bindir)+':'+os.environ['PATH'],HOME=str(d/'home'),XDG_STATE_HOME=str(d/'state'),
                     FAKE_FIRST=str(d/'first'),FAKE_SECOND=str(d/'second'),FAKE_FIRST_DONE=str(d/'done'))
            first=subprocess.Popen(['./dev','run','one'],cwd=work,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                until=time.monotonic()+20
                while not (d/'first').exists() and time.monotonic()<until and first.poll() is None:time.sleep(.05)
                self.assertTrue((d/'first').exists(),first.communicate()[1] if first.poll() is not None else 'first did not start')
                second=subprocess.run(['./dev','run','two'],cwd=work,env=env,capture_output=True,text=True,timeout=10)
                self.assertEqual(second.returncode,0,second.stderr)
                self.assertTrue((d/'second').exists())
                self.assertIsNone(first.poll(),'second run waited for the first')
                changed = subprocess.run(
                    ["./dev", "up"], cwd=work, env=dict(env, FAKE_CONFIG_HASH="CHANGED"),
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(changed.returncode, 1, changed.stderr)
                self.assertIn("active command; retry after it finishes", changed.stderr)
                self.assertEqual(first.wait(timeout=10),0,first.stderr.read())
            finally:
                if first.poll() is None:first.terminate();first.wait(timeout=5)
                first.stdout.close();first.stderr.close()

if __name__=='__main__':unittest.main()
