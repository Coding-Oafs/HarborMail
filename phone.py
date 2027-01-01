"""Optional private Tailscale Serve listener. Desktop stays independent."""
import os
from pathlib import Path
import json
import re
import secrets
import subprocess
import threading


def identity(status):
    node = status.get('Self') or {}
    name = node.get('DNSName','').rstrip('.').lower()
    user = (status.get('User') or {}).get(str(node.get('UserID'))) or {}
    login = user.get('LoginName','')
    if (status.get('BackendState')!='Running' or node.get('Tags') or not login or
            not re.fullmatch(r'[a-z0-9-]+\.[a-z0-9-]+\.ts\.net',name)):
        raise RuntimeError('Sign into Tailscale with your personal account on this PC.')
    return {'host':name+':8443','login':login}


def pairing_key(vault, config, remember):
    with vault.lock:
        saved = vault.data.get('phone_pairing')
        if remember and saved and saved.get('identity') == config:
            return saved['key']
        key = secrets.token_hex(10)
        if remember:
            vault.data['phone_pairing'] = {'identity':dict(config), 'key':key}
        else:
            vault.data.pop('phone_pairing', None)
        if remember or saved:
            vault.save()
        return key


def status(cli, *args):
    return json.loads(subprocess.check_output([cli,*args,'--json'],timeout=10,
                                             stderr=subprocess.DEVNULL))


def supervise(service, make_server, remember=False):
    cli = str(Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Tailscale'/'tailscale.exe')
    delay = 5
    config = None
    server = None
    proc = None
    previous = None
    try:
        while not service.finished.is_set():
            try:
                current = identity(status(cli,'status'))
                if config and current != config:
                    print('Tailscale identity changed. Restart Harbor Mail to pair again.',flush=True)
                    return
                existing = status(cli,'serve','status') or {}
                if '8443' in json.dumps(existing):
                    raise RuntimeError('Port 8443 already in use. Existing routes left untouched.')
                if server is None:
                    config = current
                    key = pairing_key(service.vault,config,remember)
                    server = make_server(service)
                    server.mobile = config
                    server.base_url = 'https://'+config['host']
                    server.token = key
                    threading.Thread(target=server.serve_forever,daemon=True).start()
                    print('Private address:',server.base_url,flush=True)
                    print('Private pairing key (keep secret):',key,flush=True)
                proc = subprocess.Popen([cli,'serve','--https=8443',str(server.server_port)])
                print('Starting private gateway. Wait for Tailscale confirmation.',flush=True)
                if service.finished.wait(3): return
                if proc.poll() is None:
                    delay = 5
                    previous = None
                    while proc.poll() is None:
                        if service.finished.wait(2): return
                reason = 'Tailscale Serve stopped.'
                proc = None
            except RuntimeError as exc:
                reason = str(exc)
            except (OSError, subprocess.SubprocessError, ValueError):
                reason = 'Cannot reach Tailscale. Check that the Windows service is running and signed in.'
            if previous != reason:
                print(reason,'Retrying automatically (up to 60 seconds between attempts).',flush=True)
                previous = reason
            service.finished.wait(delay)
            delay = min(delay*2,60)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
        if server:
            server.shutdown()
            server.server_close()


def start_phone(service,make_server,remember=False):
    thread = threading.Thread(target=supervise,args=(service,make_server,remember),daemon=True)
    thread.start()
    return thread
