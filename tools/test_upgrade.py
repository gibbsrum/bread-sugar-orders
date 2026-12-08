"""Exercise the upgrade transaction without modifying real tasks or shortcuts."""
import json
from pathlib import Path
import sqlite3
import tempfile
from unittest.mock import patch
from rebuild.core import DatabaseManager
from rebuild.windows import upgrader as u
from rebuild.windows.release import ROOT
from rebuild.version import VERSION


def main():
    package = ROOT / 'releases' / f'BreadSugarRebuild-LAN-Production-v{VERSION}-Windows-x64.zip'
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        folder = root/'LanProduction'
        folder.mkdir()
        host = folder/'host.json'
        host.write_text('{"database":"host.db"}')
        config = folder/'primary.json'
        config.write_text('{}')
        with sqlite3.connect(folder/'host.db') as conn:
            conn.execute('CREATE TABLE head(owner TEXT)')
            conn.execute('INSERT INTO head VALUES(NULL)')
        conn.close()
        install = root/'Programs/client'
        old = DatabaseManager(root/'LanPrimaryClient/orders.db')
        old.save_product('TEST01','升级前商品','1')
        previous = {'Execute':'original.exe','Arguments':'','WorkingDirectory':''}
        with patch.object(u,'powershell',return_value='') as shell, patch.object(u,'verify') as health:
            shell.side_effect = lambda cmd, **kw: json.dumps(previous) if 'ConvertTo-Json' in cmd else ''
            backup = u.upgrade(package,root,install,host,config)
            assert (backup/'LanPrimaryClient/orders.db').is_file()
            assert (install/'店铺二.exe').is_file()
            assert old.get_product('TEST01')[1]=='升级前商品'
            health.assert_called_once_with(config)
            for cmd in [u.TASK+u.STOP,u.TASK+u.START]:
                assert any(call.args[0]==cmd for call in shell.call_args_list)
            assert any(call.args[0]==u.TASK+u.WAIT_STOP for call in shell.call_args_list)
            real_rename = Path.rename
            blocked = PermissionError('directory in use')
            blocked.winerror = 32
            def locked(path, target):
                if path == install:
                    raise blocked
                return real_rename(path, target)
            with patch.object(Path, 'rename', locked), patch.object(u.time, 'monotonic', side_effect=[0, 21]):
                try: u.upgrade(package,root,install,host,config)
                except RuntimeError as exc: assert '桌面' in str(exc)
                else: raise AssertionError('missing lock timeout')
            assert (install/'店铺二.exe').exists()
            assert shell.call_args.args[0] == u.TASK+u.START
            with patch.object(Path, 'rename', side_effect=[blocked, None]) as rename, patch.object(u.time,'sleep'):
                u.move_directory(install, backup/'retry-test')
                assert rename.call_count == 2
            (install/'previous.marker').touch()
            health.side_effect=ValueError('simulated health failure')
            with patch.object(u.time,'sleep'):
                try: u.upgrade(package,root,install,host,config)
                except ValueError: pass
                else: raise AssertionError('missing rollback')
            assert (install/'previous.marker').exists()
            assert any(call.args[0]==u.TASK+u.RESTORE for call in shell.call_args_list)
            health.side_effect=None
            cfg=root/'secondary.json'
            cfg.write_text('{"certificate":"old.pem"}')
            (root/'old.pem').write_text('test certificate')
            secondary=root/'SecondaryInstall'
            u.upgrade(package,root,secondary,None,cfg)
            assert (secondary/'certificate.pem').read_text()=='test certificate'
            with sqlite3.connect(folder/'host.db') as conn:
                conn.execute("UPDATE head SET owner='active'")
            conn.close()
            try: u.upgrade(package,root,install,host,config)
            except ValueError: pass
            else: raise AssertionError('accepted active checkout')
    print('PASS host upgrade, client backup, secondary configuration, rollback and active-owner guard')


if __name__ == '__main__':
    main()

