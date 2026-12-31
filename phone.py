"""Optional private Tailscale Serve listener. Desktop stays independent."""
import atexit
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


def start_phone(service,make_server):
    def status(*args):
        return json.loads(subprocess.check_output(['tailscale',*args,'--json'],timeout=10))
    config = identity(status('status'))
    existing = status('serve','status') or {}
    if '8443' in json.dumps(existing):
        raise RuntimeError('Port 8443 already configured in Tailscale. Existing settings left unchanged.')
    server = make_server(service)
    server.mobile = config
    server.base_url = 'https://'+config['host']
    server.token = secrets.token_hex(10)
    proc = subprocess.Popen(['tailscale','serve','--https=8443',str(server.server_port)])
    atexit.register(proc.terminate)
    def watch():
        proc.wait()
        print('Private phone listener stopped.',flush=True)
        server.shutdown()
        server.server_close()
    threading.Thread(target=server.serve_forever,daemon=True).start()
    threading.Thread(target=watch,daemon=True).start()
    print('After Serve starts, open',server.base_url,'on your Tailscale device.',flush=True)
    print('Private pairing key (keep secret, changes each launch):',server.token,flush=True)
