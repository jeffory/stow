"""Local FTP, FTPS, SFTP, S3 and WebDAV servers with sample files, for the live and end-to-end tests.

    servers.py FOLDER          start everything, write FOLDER/ready, run until terminated

FOLDER is emptied of earlier sample data and holds keys, logs and credentials. Each server is a
process of its own, so that one going wrong cannot disturb the others.
"""
import getpass, hashlib, os, shutil, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
FTP, FTPS, SFTP, SSHD, S3, MOTO, DAV, DAVS = 2121, 2122, 2200, 2222, 5555, 5556, 8480, 8443


def seed(folder):
    shutil.rmtree(folder, ignore_errors=True)
    for d in ('site/assets/img', 'logs', 'empty'):
        os.makedirs(f'{folder}/{d}')
    files = {
        'readme.txt': f'hello from {os.path.basename(folder)}\n', 'site/index.html': '<h1>hi</h1>' * 50,
        'site/assets/app.css': 'body{}' * 300, 'naïve café & co.txt': 'unicode', ' spaced  name.txt': 'sp',
        **{'logs/log-%03d.txt' % i: 'x' * (i * 37) for i in range(300)},
    }
    for name, text in files.items():
        with open(f'{folder}/{name}', 'w') as f: f.write(text)
    with open(f'{folder}/site/assets/img/logo.bin', 'wb') as f: f.write(os.urandom(70000))
    with open(f'{folder}/big.bin', 'wb') as f: f.write(os.urandom(1 << 20) * 40)


def ftp(root, tls):
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler, TLS_FTPHandler, ThrottledDTPHandler
    from pyftpdlib.servers import FTPServer
    users = DummyAuthorizer()
    users.add_user('demo', 'secret', f'{root}/data/{"ftps" if tls else "ftp"}', perm='elradfmwMT')
    handler = TLS_FTPHandler if tls else FTPHandler
    handler.authorizer = users
    if tls:
        handler.certfile = f'{root}/combo.pem'
        handler.tls_control_required = handler.tls_data_required = True
    else:
        # Slow enough to watch and cancel a transfer.
        class Slow(ThrottledDTPHandler): read_limit = write_limit = 12 << 20
        handler.dtp_handler = Slow
    FTPServer(('127.0.0.1', FTPS if tls else FTP), handler).serve_forever()


def sftp(root):
    import asyncio, asyncssh
    class Login(asyncssh.SSHServer):
        def begin_auth(self, user): return True
        def password_auth_supported(self): return True
        def validate_password(self, user, password): return (user, password) == ('demo', 'secret')
    class Files(asyncssh.SFTPServer):
        def __init__(self, channel): super().__init__(channel, chroot=f'{root}/data/sftp'.encode())
    if not os.path.exists(f'{root}/hostkey'):
        asyncssh.generate_private_key('ssh-ed25519').write_private_key(f'{root}/hostkey')
    async def run():
        await asyncssh.listen('127.0.0.1', SFTP, server_host_keys=[f'{root}/hostkey'], server_factory=Login, sftp_factory=Files)
        await asyncio.Event().wait()
    asyncio.run(run())


def fill_s3(root):
    import boto3
    from botocore.config import Config
    from concurrent.futures import ThreadPoolExecutor
    from s3_gate import KEY, SECRET
    s3 = boto3.client('s3', endpoint_url=f'http://127.0.0.1:{S3}', region_name='us-east-1', aws_access_key_id=KEY, aws_secret_access_key=SECRET,
        config=Config(max_pool_connections=12, retries={'max_attempts': 0}, s3={'addressing_style': 'path'}, request_checksum_calculation='when_required'))
    for attempt in range(100):
        try: s3.create_bucket(Bucket='media'); break
        except Exception:
            if attempt == 99: raise
            time.sleep(.1)
    s3.create_bucket(Bucket='backups')
    puts = [('backups', 'many/%04d.txt' % i, b'x') for i in range(1200)]
    base = f'{root}/data/ftp'
    for folder, _, names in os.walk(base):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, 'rb') as f: puts.append(('media', os.path.relpath(path, base), f.read()[:3 << 20]))
    with ThreadPoolExecutor(8) as pool: list(pool.map(lambda p: s3.put_object(Bucket=p[0], Key=p[1], Body=p[2]), puts))
    with open(f'{root}/s3cred', 'w') as f: f.write(f'{KEY} {SECRET}')


def keys(root):
    if not os.path.exists(f'{root}/cert.pem'):
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', f'{root}/key.pem', '-out', f'{root}/cert.pem',
            '-days', '30', '-subj', '/CN=localhost'], check=True, stderr=subprocess.DEVNULL)
    with open(f'{root}/combo.pem', 'w') as f: f.write(open(f'{root}/key.pem').read() + open(f'{root}/cert.pem').read())
    for name in ('ossh_host', 'ossh_user', 'ossh_other'):
        if not os.path.exists(f'{root}/{name}'):
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', f'{root}/{name}'], check=True)
    shutil.copy(f'{root}/ossh_user.pub', f'{root}/authorized')
    os.chmod(f'{root}/authorized', 0o600)
    # Keys that fake_aws.py lends, each with its end.
    open(f'{root}/temporary', 'w').close()
    with open(f'{root}/sshd.conf', 'w') as f:
        f.write(f'Port {SSHD}\nListenAddress 127.0.0.1\nHostKey {root}/ossh_host\nAuthorizedKeysFile {root}/authorized {root}/temporary\nStrictModes no\n'
            f'UsePAM no\nPasswordAuthentication no\nPidFile {root}/sshd.pid\nSubsystem sftp internal-sftp -d {root}/data/ossh\n')
    with open(f'{root}/user', 'w') as f: f.write(getpass.getuser())


def apache(root):
    """Settings for the Apache that macOS ships: WebDAV over HTTP with Basic authentication."""
    import base64
    os.makedirs(f'{root}/apache', exist_ok=True)
    with open(f'{root}/apache/users', 'w') as f:
        f.write('demo:{SHA}' + base64.b64encode(hashlib.sha1(b'secret').digest()).decode() + '\n')
    modules = ('mpm_event', 'unixd', 'authn_core', 'authn_file', 'authz_core', 'authz_user', 'auth_basic', 'dav', 'dav_fs')
    with open(f'{root}/apache/httpd.conf', 'w') as f:
        f.write(''.join(f'LoadModule {m}_module /usr/libexec/apache2/mod_{m}.so\n' for m in modules) + f"""
ServerName localhost
ServerRoot "{root}/apache"
DefaultRuntimeDir "{root}/apache"
PidFile "{root}/apache/pid"
Mutex "file:{root}/apache"
ErrorLog /dev/stderr
DavLockDB "{root}/apache/locks"
Listen 127.0.0.1:{DAV}
DocumentRoot "{root}/data/dav"
<Directory "{root}/data/dav">
    Dav On
    AuthType Basic
    AuthName stow
    AuthUserFile "{root}/apache/users"
    Require valid-user
</Directory>
""")


def davs(root):
    """WebDAV over HTTPS with Digest authentication. Not Apache: the LibreSSL in the one macOS
    ships cannot read the greeting of a current OpenSSL."""
    from cheroot import wsgi
    from cheroot.ssl.pyopenssl import pyOpenSSLAdapter
    from wsgidav.wsgidav_app import WsgiDAVApp
    app = WsgiDAVApp({
        'provider_mapping': {'/': f'{root}/data/davs'}, 'verbose': 1,
        'http_authenticator': {'accept_basic': False, 'accept_digest': True, 'default_to_digest': True},
        'simple_dc': {'user_mapping': {'*': {'demo': {'password': 'secret'}}}},
    })
    server = wsgi.Server(('127.0.0.1', DAVS), app)
    server.ssl_adapter = pyOpenSSLAdapter(f'{root}/cert.pem', f'{root}/key.pem')
    server.start()


def main(root):
    os.makedirs(root, exist_ok=True)
    if os.path.exists(f'{root}/ready'): os.remove(f'{root}/ready')
    for name in ('ftp', 'ftps', 'sftp', 'ossh', 'ssm', 'dav', 'davs'): seed(f'{root}/data/{name}')
    keys(root)
    apache(root)
    me = [sys.executable, '-u', '-W', 'ignore', os.path.abspath(__file__), root]
    aws = dict(os.environ, AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_DEFAULT_REGION='us-east-1')
    commands = {
        'ftp': me + ['ftp'], 'ftps': me + ['ftps'], 'sftp': me + ['sftp'], 'davs': me + ['davs'],
        'sshd': ['/usr/sbin/sshd', '-D', '-e', '-f', f'{root}/sshd.conf'],
        'moto': [os.path.join(os.path.dirname(sys.executable), 'moto_server'), '-H', '127.0.0.1', '-p', str(MOTO)],
        's3': [sys.executable, '-u', f'{HERE}/s3_gate.py'],
        'apache': ['/usr/sbin/httpd', '-D', 'FOREGROUND', '-f', f'{root}/apache/httpd.conf'],
    }
    running = {}
    def stop(*_): sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        for name, command in commands.items():
            running[name] = subprocess.Popen(command, env=aws, stdout=open(f'{root}/{name}.log', 'w'), stderr=subprocess.STDOUT)
        fill_s3(root)
        with open(f'{root}/ready', 'w') as f: f.write('ok')
        print('ready', flush=True)
        while True:
            for name, process in running.items():
                if process.poll() is not None: sys.exit(f'{name} stopped, see {root}/{name}.log')
            time.sleep(.5)
    finally:
        for process in running.values(): process.terminate()
        for process in running.values(): process.wait()


if __name__ == '__main__':
    root = os.path.abspath(sys.argv[1])
    part = sys.argv[2] if len(sys.argv) > 2 else ''
    if part in ('ftp', 'ftps'): ftp(root, part == 'ftps')
    elif part == 'sftp': sftp(root)
    elif part == 'davs': davs(root)
    else: main(root)
