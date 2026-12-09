import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1]/'dev-mount-guard'
loader=importlib.machinery.SourceFileLoader('dev_mount_guard',str(PATH))
spec=importlib.util.spec_from_loader(loader.name,loader)
guard=importlib.util.module_from_spec(spec);loader.exec_module(guard)

class MountGuardTests(unittest.TestCase):
 def test_stops_idle_matching_dev_before_inspection(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);stopped=[]
   old={'Id':'old','Mounts':[{'Type':'bind','RW':True,'Source':d,'Destination':d}], 'Config':{'Labels':{'com.corthex.seoul-dev':'1','com.corthex.worktree':d,'com.docker.compose.project':'test','com.docker.compose.service':'dev'}}}
   def run(*cmd):
    if cmd[:3]==('docker','ps','-q'):return 'old\n'
    if cmd[:2]==('docker','top'):return 'PID COMMAND\n1 /sbin/docker-init -- sleep infinity\n2 sleep infinity\n'
    if cmd[:2]==('docker','stop'):stopped.append(True);return 'old\n'
    raise AssertionError(cmd)
   def inspect(ids):return [{'State':{'Running':False}}] if stopped else [old]
   with patch.object(guard,'run',run),patch.object(guard,'inspect',inspect):guard.stop(root,'test')
   self.assertEqual([True],stopped)
 def test_busy_or_foreign_containers_are_not_stopped(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);old={'Id':'old','Mounts':[{'Type':'bind','RW':True,'Source':d,'Destination':d}], 'Config':{'Labels':{'com.corthex.seoul-dev':'1','com.corthex.worktree':d,'com.docker.compose.project':'test','com.docker.compose.service':'dev'}}}
   calls=[]
   def run(*cmd):
    calls.append(cmd)
    if cmd[:3]==('docker','ps','-q'):return 'old\n'
    if cmd[:2]==('docker','top'):return 'PID COMMAND\n1 sleep infinity\n2 python3 active-test.py\n'
    raise AssertionError(cmd)
   with patch.object(guard,'run',run),patch.object(guard,'inspect',return_value=[old]):
    with self.assertRaises(RuntimeError):guard.stop(root,'test')
   self.assertFalse(any(c[:2]==('docker','stop') for c in calls))
 def test_post_create_source_mismatch_is_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)/'work';root.mkdir();path=root/'.claude';path.mkdir()
   override=Path(d)/'mounts.json';override.write_text(json.dumps({'services':{'dev':{'volumes':[{'source':str(path),'target':str(path),'read_only':True}]}}}))
   obj={'State':{'Running':False},'Config':{'Labels':{'com.corthex.worktree':str(root),'com.corthex.seoul-dev':'1'}},'Mounts':[{'Type':'bind','RW':False,'Source':str(Path(d)/'wrong'),'Destination':str(path)}]}
   with patch.object(guard,'run',return_value='new'),patch.object(guard,'inspect',return_value=[obj]):
    with self.assertRaises(RuntimeError):guard.verify(root,'test',override)
 def test_post_create_symlink_is_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)/'work';root.mkdir();external=Path(d)/'external';external.mkdir();path=root/'.vscode';path.mkdir()
   override=Path(d)/'mounts.json';override.write_text(json.dumps({'services':{'dev':{'volumes':[{'source':str(path),'target':str(path),'read_only':True}]}}}))
   path.rmdir();path.symlink_to(external,target_is_directory=True)
   with self.assertRaises(RuntimeError):guard.verify(root,'test',override)
if __name__=='__main__':unittest.main()
