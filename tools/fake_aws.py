#!/usr/bin/env python3
"""Stands in for the `aws` command and its Session Manager plugin, for the tests.

Knows the two commands Stow uses, and forwards every instance to the test server's sshd. Needs
STOW_TEST_SERVERS, the folder given to tools/servers.sh. Some profiles and instances fail on purpose.
As with the real pair, `aws` ignores SIGINT while the plugin runs, and the plugin ends on it.
"""
import datetime, json, os, signal, socket, subprocess, sys, threading, time

ROOT = os.environ['STOW_TEST_SERVERS']
WORDS = [a for a in sys.argv[1:] if not a.startswith('--')]
OPTIONS = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
API = 'An error occurred (%s) when calling the %s operation: %s'
BY_PROFILE = {
    'expired': 'Error loading SSO Token: Token for work does not exist',
    'nobody': 'The config profile (nobody) could not be found',
    'noplugin': 'SessionManagerPlugin is not found. Please refer to SessionManager Documentation here: http://docs.aws.amazon.com/console/systems-manager/session-manager-plugin-not-found',
    'noregion': 'You must specify a region. You can also configure your region by running "aws configure".',
}


def log(text):
    with open(f'{ROOT}/aws.log', 'a') as f: f.write(f'{time.time():.2f} {os.getpid()} {text}\n')


def fail(text):
    print('\n' + text, file=sys.stderr)
    sys.exit(254)


def pump(a, b):
    try:
        while data := a.recv(65536): b.sendall(data)
    except OSError: pass
    for s in (a, b):
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass


def plugin(target, port):
    def end(*_):
        log(f'end {target}')
        print('Terminate signal received, exiting.', flush=True)
        os._exit(0)
    signal.signal(signal.SIGINT, end)
    listener = socket.create_server(('127.0.0.1', 0))
    print(f'\nStarting session with SessionId: test-0123\nPort {listener.getsockname()[1]} opened for sessionId test-0123.', end='', flush=True)
    print('\nWaiting for connections...', flush=True)
    if target.endswith('b1ef'): threading.Timer(4, lambda: (log(f'timeout {target}'), os._exit(0))).start()
    while True:
        near, _ = listener.accept()
        print('\nConnection accepted for session [test-0123]', flush=True)
        try: far = socket.create_connection(('127.0.0.1', 2222 if port == 22 else port))
        except OSError:
            print('\nConnection to destination port failed, check SSM Agent logs.', flush=True)
            near.close()
            continue
        for pair in ((near, far), (far, near)): threading.Thread(target=pump, args=pair, daemon=True).start()


def main():
    if WORDS[:1] == ['plugin']: return plugin(WORDS[1], int(WORDS[2]))
    profile = OPTIONS.get('profile', '')
    log(' '.join(sys.argv[1:]))
    time.sleep(.3)
    if profile in BY_PROFILE: fail(BY_PROFILE[profile])
    if WORDS == ['ssm', 'start-session']:
        assert OPTIONS['document-name'] == 'AWS-StartPortForwardingSession'
        target, ports = OPTIONS['target'], json.loads(OPTIONS['parameters'])['portNumber']
        if profile == 'denied': fail(API % ('AccessDeniedException', 'StartSession', f'User: x is not authorized to perform: ssm:StartSession on resource: {target}'))
        if target.endswith('dead'): fail(API % ('TargetNotConnected', 'StartSession', f'{target} is not connected.'))
        child = subprocess.Popen([sys.executable, __file__, 'plugin', target, ports[0]], stdin=subprocess.DEVNULL)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        sys.exit(child.wait())
    if WORDS == ['ec2-instance-connect', 'send-ssh-public-key']:
        if profile == 'nolend': fail(API % ('AccessDeniedException', 'SendSSHPublicKey', 'User: x is not authorized to perform: ec2-instance-connect:SendSSHPublicKey'))
        assert OPTIONS['ssh-public-key'].startswith('file://')
        with open(OPTIONS['ssh-public-key'][7:]) as f: key = f.read().strip()
        end = datetime.datetime.now() + datetime.timedelta(seconds=60)
        if profile != 'unused':
            with open(f'{ROOT}/temporary', 'a') as f: f.write(f'expiry-time="{end:%Y%m%d%H%M%S}" {key}\n')
        return print('{"RequestId": "test", "Success": true}')
    fail('aws: error: argument command: Invalid choice')


if __name__ == '__main__': main()
