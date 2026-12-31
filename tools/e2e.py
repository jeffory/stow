"""Plays complete workflows through the real app loop against the local test servers.

    tools/servers.sh SERVERS
    blood build stow.e2e.main -o stow-e2e
    python3 tools/e2e.py SERVERS OUT ./stow-e2e [NAME...]     add --visible to watch one

Scripts run side by side. OUT receives each run's settings, its home folder and screenshots; it
must be a folder of its own, because earlier runs in it are deleted. The steps are those of
src/e2e.blood: `until` waits for a line of the app's state, the rest is pointer and keyboard input.
"""
import getpass, http.client, os, shutil, subprocess, sys, time

ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
SRV, OUT, APP = (os.path.abspath(a) for a in ARGS[:3])
cred = open(SRV + '/s3cred').read().split()
SCRIPTS = {}

BASE={'ftp':'/','ftps':'/','sftp':'/','ossh':SRV+'/data/ossh/','ssm':SRV+'/data/ssm/','s3':'/media/','dav':'/','davs':'/'}
def form(tab,host,port,user,secret,extra=''):
    return f'''key cmd t
until dialog connect
sleep 400
click connect/protocol/items/#{tab}
sleep 100
click connect/server/host/input/edit
type {host}
'''+(f'click connect/server/port/input/edit\ntype {port}\n' if port else '')+f'''click connect/user/input/edit
type {user}
'''+(f'click connect/secret/line/mask\ntype {secret}\n' if secret else '')+extra+'''click connect/foot/ok/action
'''
def ssm(instance, profile=''):
    """SFTP through Session Manager, with a temporary key."""
    return f'''key cmd t
until dialog connect
sleep 400
click connect/ssm
until user=ec2-user
click connect/server/host/input/edit
type {instance}
'''+(f'click connect/aws/profile/input/edit\ntype {profile}\n' if profile else '')+f'''click connect/user/input/edit
key cmd a
type {getpass.getuser()}
click connect/more/path/input/edit
type {SRV}/data/ssm
sleep 100
shot ssm-form
click connect/foot/ok/action
'''
CONNECT={
 'ftp':form(1,'127.0.0.1',2121,'demo','secret'),
 'ftps':form(2,'127.0.0.1',2122,'demo','secret')+'until fault=FaultKind.Certificate\nsleep 200\nshot ftps-cert\nclick remote/area/fault/actions/edit/action\nuntil dialog connect\nsleep 400\nclick connect/tls\nclick connect/foot/ok/action\n',
 'sftp':form(0,'127.0.0.1',2200,'demo','secret')+'until fault=FaultKind.HostNew\nsleep 200\nshot sftp-hostkey\nclick remote/area/fault/actions/trust/action\n',
 'ossh':form(0,'127.0.0.1',2222,getpass.getuser(),'',f'click connect/key/file/input/edit\ntype {SRV}/ossh_user\nclick connect/more/path/input/edit\ntype {SRV}/data/ossh\n')+'until fault=FaultKind.HostNew\nclick remote/area/fault/actions/trust/action\n',
 'ssm':ssm('i-0123456789abcdef0')+'until fault=FaultKind.HostNew\nsleep 200\nshot ssm-hostkey\nclick remote/area/fault/actions/trust/action\n',
 's3':form(3,'http://127.0.0.1:5555',None,cred[0],cred[1],'click connect/more/bucket/input/edit\ntype media\nclick connect/more/name/input/edit\ntype Media bucket\n'),
 'dav':form(4,'127.0.0.1',8480,'demo','secret','click connect/http\n'),
 'davs':form(4,'127.0.0.1',8443,'demo','secret')+'until fault=FaultKind.Certificate\nsleep 200\nshot davs-cert\nclick remote/area/fault/actions/edit/action\nuntil dialog connect\nsleep 400\nclick connect/tls\nshot davs-form\nclick connect/foot/ok/action\n',
}
def flow(n):
    b=BASE[n]; w=b+'work'
    return CONNECT[n]+f'''until phase=Phase.Ready
until Side.Remote has readme.txt
until Side.Local has photo.png
click remote/head/tools/mkdir/action
until dialog name
sleep 300
type work
key enter
until Side.Remote has work
sleep 400
dclick remote:work
until Side.Remote path={w} rows=0
press local:photo.png
over 700,400
over 950,500
until aim Side.Remote ok=true folder=false
sleep 150
shot {n}-drag
release 950,500
until Side.Remote has photo.png (3000)
until transfer photo.png Stage.Done
# a folder, onto a folder made there
click 950,640
until focus=Side.Remote
key cmd shift n
until dialog name
sleep 300
type in box
key enter
until Side.Remote has in box
sleep 400
press local:docs
over 700,400
over remote:in_box
until aim Side.Remote ok=true folder=true
sleep 150
shot {n}-into-folder
release remote:in_box
until transfer docs Stage.Done 4/4
dclick remote:in_box
until Side.Remote has docs
key backspace
until Side.Remote has photo.png
# the same file again: ask, then keep both
press local:photo.png
over 700,400
over 950,480
release 950,480
until dialog clash photo.png
sleep 400
shot {n}-clash
click clash/foot/both/action
until Side.Remote has photo 2.png (3000)
sleep 400
# rename
click remote:photo_2.png
key f2
until dialog name value=photo 2.png
sleep 300
key cmd a
type renamed é.png
key enter
until Side.Remote has renamed é.png (3000)
gone Side.Remote has photo 2.png
sleep 400
# move within the server by dragging
press remote:renamed_é.png
over 900,420
over remote:in_box
until aim Side.Remote ok=true folder=true
release remote:in_box
gone Side.Remote has renamed é.png
# download a folder by dragging it back
press remote:in_box
over 800,500
over 500,440
until aim Side.Local ok=true
release 500,440
until transfer in box Stage.Done
until Side.Local has in box
sleep 200
shot {n}-done
# delete everything again
key cmd ["""
'''.split('key cmd ["""')[0]+f'''key cmd up
until Side.Remote has readme.txt
click remote:work
key cmd backspace
until dialog delete 1
sleep 300
shot {n}-delete
click delete/place/panel/actions/confirm/action
until toast work deleted
gone Side.Remote has work
'''
for n in BASE: SCRIPTS[n]=flow(n)
R='until phase=Phase.Ready\nuntil Side.Remote has readme.txt\nsleep 400\n'
def w(n,t): SCRIPTS[n]=t
# tabs, and dragging across them
w('tabs',CONNECT['ftp']+R+'press remote:site\nrelease remote:site\n'+CONNECT['s3']+'until tabs=2 phase=Phase.Ready\nuntil Side.Remote path=/media \nsleep 400\n'+'''shot tabs-two
key cmd 1
until tab=0
until Side.Remote path=/ 
press local:notes.txt
over 700,400
over tab:1
until tab=1
sleep 100
shot tabs-dragover
over 950,480
until aim Side.Remote ok=true
release 950,480
until Side.Remote has notes.txt (6)
click remote:notes.txt
key cmd backspace
until dialog delete 1
sleep 300
click delete/place/panel/actions/confirm/action
gone Side.Remote has notes.txt
sleep 400
key ctrl tab
until tab=0
key ctrl shift tab
until tab=1
mclick tab:1
until tabs=1
key cmd w
until tabs=0
''')
# progress, cancel, retry, queue
w('queue',CONNECT['ftp']+R+'''click remote/head/tools/mkdir/action
until dialog name
sleep 300
type work2
key enter
until Side.Remote has work2
sleep 400
dclick remote:work2
until Side.Remote path=/work2 rows=0
click local:large.iso
shiftclick local:photo.png
until picked=3
click local/foot/send
until transfer large.iso Stage.Running
sleep 1500
shot queue-running
click transfer:large.iso/stop
until transfer large.iso Stage.Cancelled
until transfer photo.png Stage.Done
until busy=0
gone large.iso.stowpart
gone Side.Remote has large.iso
sleep 200
shot queue-cancelled
click transfer:large.iso/retry
until transfer large.iso Stage.Running
until Side.Remote has large.iso (60000000)
until transfer large.iso Stage.Done 60000000/60000000
click work/queue/bar/clear/action
gone transfer
click 950,480
key cmd up
until Side.Remote has readme.txt
click remote:work2
key cmd backspace
until dialog delete 1
sleep 300
click delete/place/panel/actions/confirm/action
gone Side.Remote has work2
''')
# lists: keyboard, filter, sorting, scrolling, menu, palette, theme, hidden files
w('lists',CONNECT['sftp']+'until Side.Remote has readme.txt\nsleep 400\n'+'''dclick remote:logs
until Side.Remote path=/logs rows=300
wheel 950,400 900
wheel 950,400 900
sleep 400
shot lists-scrolled
key end
until Side.Remote path=/logs rows=300 picked=1
sleep 300
shot lists-end
key cmd a
until picked=300
key escape
click remote/head/tools/filter/edit
type 12
until Side.Remote path=/logs rows=1
sleep 200
shot lists-filter
key cmd a
key backspace
until rows=300
key escape
key cmd up
until Side.Remote has readme.txt
click remote/columns/Size
sleep 200
shot lists-sorted
click local:docs
key down
key down
until picked=1
key shift down
until picked=2
click local:docs
key enter
until lists/home/docs rows=2
key backspace
until lists/home rows=4
key cmd shift .
until Side.Local has .hidden
key cmd shift .
gone Side.Local has .hidden
rclick remote:readme.txt
until menu=true
sleep 200
shot lists-menu
key escape
until menu=false
key cmd k
until dialog palette
sleep 400
type dark
sleep 200
shot lists-palette
key enter
until dark=false
until dialog none
sleep 500
shot lists-light
''')
# saved sites, unsaved tabs, wrong password
w('sites',CONNECT['ftp'].replace('type secret','type wrong')+'''until fault=FaultKind.Auth
sleep 300
shot sites-login
click remote/area/fault/actions/edit/action
until dialog connect
until secret=5
sleep 400
click connect/secret/line/mask
key cmd a
type secret
click connect/foot/ok/action
until phase=Phase.Ready
until tabs=1
until Side.Remote has readme.txt
sleep 400
click close
'''.replace('click close\n','key cmd w\nuntil tabs=0\nsleep 300\n')+'''click side/sites/#0
until tabs=1 phase=Phase.Ready
sleep 300
key cmd w
until tabs=0
click side/sites/#0/edit/action
until dialog connect
sleep 400
shot sites-edit
click connect/foot/forget/action
until dialog forget
sleep 400
click forget/place/panel/actions/confirm/action
until dialog none
gone site 127
sleep 400
key cmd t
until dialog connect
sleep 400
click connect/server/host/input/edit
type sftp://demo@127.0.0.1:2200/site
click connect/secret/line/mask
type nope
click connect/foot/once/action
until fault=FaultKind.HostNew
sleep 400
click remote/area/fault/actions/trust/action
until fault=FaultKind.Auth
click remote/area/fault/actions/edit/action
until dialog connect
sleep 400
click connect/secret/line/mask
key cmd a
type secret
click connect/foot/once/action
until phase=Phase.Ready
until tabs=1
until Side.Remote path=/site
gone site 127
''')
# files dropped from Finder
w('finder',CONNECT['sftp']+'until Side.Remote has readme.txt\nsleep 400\n'+f'''finder remote:empty {OUT}/local/docs {OUT}/local/notes.txt
until transfer notes.txt Stage.Done
until transfer docs Stage.Done
dclick remote:empty
until Side.Remote path=/empty rows=2
key cmd a
key cmd backspace
until dialog delete 2
sleep 300
click delete/place/panel/actions/confirm/action
until Side.Remote path=/empty rows=0
''')

# a file edited in another app: asked for each save, never over someone else's change
w('edit',CONNECT['ossh']+R+f'''dclick remote:empty
until Side.Remote path={BASE["ossh"]}empty rows=0
click local:notes.txt
key cmd enter
until Side.Remote has notes.txt (6)
sleep 400
click remote:notes.txt
key cmd e
until dialog upload doubt=Doubt.None
sleep 400
shot edit-ask
click upload/place/panel/actions/confirm/action
until toast notes.txt uploaded
until Side.Remote has notes.txt (13)
until edit notes.txt EditStage.Open unsent=false
# opened and saved again, but not now
click edit:notes.txt
until dialog upload doubt=Doubt.None
sleep 400
click upload/place/panel/actions/cancel/action
until dialog none
until edit notes.txt EditStage.Open unsent=true
sleep 400
shot edit-unsent
until Side.Remote has notes.txt (13)
# meanwhile the file on the server is replaced
click local:notes.txt
key cmd enter
until dialog clash notes.txt
sleep 400
click clash/foot/replace/action
until Side.Remote has notes.txt (6)
sleep 400
click edit:notes.txt
until dialog upload doubt=Doubt.None
sleep 400
click upload/place/panel/actions/confirm/action
until dialog upload doubt=Doubt.Changed
sleep 400
shot edit-conflict
click upload/place/panel/actions/confirm/action
until Side.Remote has notes.txt (20)
until edit notes.txt EditStage.Open unsent=false
# closing the window with something unsent
click edit:notes.txt
until dialog upload
sleep 400
click upload/place/panel/actions/cancel/action
until dialog none
sleep 300
close
until dialog leave
sleep 400
shot edit-leave
click leave/place/panel/actions/cancel/action
until dialog none
sleep 300
click edit:notes.txt
until dialog upload
sleep 400
click upload/place/panel/actions/confirm/action
until Side.Remote has notes.txt (27)
until edit notes.txt EditStage.Open unsent=false
click edit:notes.txt/stop
gone edit notes.txt
click remote:notes.txt
key cmd backspace
until dialog delete 1
sleep 300
click delete/place/panel/actions/confirm/action
until Side.Remote path={BASE["ossh"]}empty rows=0
''')

# The tunnel goes with its last tab, comes back with the next, and one login error names its cure.
TRUST='until fault=FaultKind.HostNew\nclick remote/area/fault/actions/trust/action\nuntil phase=Phase.Ready\nuntil Side.Remote has readme.txt\nsleep 400\n'
w('ssm-tabs',ssm('i-0123456789abc7ab5')+TRUST+'''click side/sites/#0
until tabs=2 phase=Phase.Ready
until Side.Remote has readme.txt
key cmd w
until tabs=1
sleep 1000
dclick remote:logs
until rows=300
key cmd w
until tabs=0
sleep 1000
click side/sites/#0
until tabs=1 phase=Phase.Ready
until Side.Remote has readme.txt
''')
# AWS ends the session by itself after four seconds.
w('ssm-ends',ssm('i-0123456789abcb1ef')+TRUST+'''sleep 4500
dclick remote:logs
until rows=300
''')
w('ssm-login',ssm('i-0123456789abc1061','expired')+'''until fault=FaultKind.Auth Your AWS login has expired
sleep 300
shot ssm-expired
click remote/area/fault/actions/edit/action
until dialog connect
sleep 400
click connect/aws/profile/input/edit
key cmd a
key backspace
click connect/foot/ok/action
'''+TRUST)
# How often each of these had to open a tunnel. All of them must be gone when the app is.
TUNNELS = {'ssm': ('i-0123456789abcdef0', 1), 'ssm-tabs': ('i-0123456789abc7ab5', 2), 'ssm-ends': ('i-0123456789abcb1ef', 2), 'ssm-login': ('i-0123456789abc1061', 2)}

# a second start with the same settings: the site is still there, its password is asked for again
w('restart','until site 127.0.0.1\nclick side/sites/#0\nuntil fault=FaultKind.Auth\n')
SEED = {'restart': '{"sites":[{"id":1,"protocol":"Ftp","host":"127.0.0.1","port":2121,"user":"demo"}],"dark":false,"next_id":2}',
    'edit': f'{{"sites":[],"dark":true,"next_id":1,"editor":"{OUT}/Test Editor.app"}}'}
# An app that saves a change into every file it is asked to open.
EDITOR = '''on open these
repeat with one in these
do shell script "printf ' edited' >> " & quoted form of POSIX path of one
end repeat
end open'''


def play(name):
    base = f'{OUT}/{name}'
    shutil.rmtree(base, ignore_errors=True)
    shutil.copytree(f'{OUT}/local', f'{base}/home')
    os.makedirs(f'{base}/settings')
    if name in SEED:
        with open(f'{base}/settings/sites.json', 'w') as f: f.write(SEED[name])
    with open(f'{base}/script.txt', 'w') as f: f.write(SCRIPTS[name])
    env = dict(os.environ, HOME=f'{base}/home', STOW_HOME=f'{base}/settings', STOW_SCRIPT=f'{base}/script.txt', STOW_SHOTS=f'{OUT}/shots',
        STOW_TEST_SERVERS=SRV, STOW_AWS=f'{os.path.dirname(os.path.abspath(__file__))}/fake_aws.py')
    if '--visible' in sys.argv: env['STOW_VISIBLE'] = '1'
    return subprocess.Popen([APP], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def tunnels_wrong(name):
    instance, wanted = TUNNELS[name]
    opened = sum('start-session' in line and instance in line for line in open(f'{SRV}/aws.log'))
    left = subprocess.run(['pgrep', '-f', f'fake_aws.py.*{instance}'], capture_output=True, text=True).stdout.split()
    return f'{opened} tunnels opened instead of {wanted}, {len(left)} left' if opened != wanted or left else ''


def main():
    if os.path.exists(f'{SRV}/aws.log'): os.remove(f'{SRV}/aws.log')
    names = ARGS[3:] or list(SCRIPTS)
    os.makedirs(f'{OUT}/shots', exist_ok=True)
    shutil.rmtree(f'{OUT}/local', ignore_errors=True)
    os.makedirs(f'{OUT}/local/docs')
    for name, data in (('notes.txt', b'notes\n'), ('photo.png', b'x' * 3000), ('docs/a.md', b'a\n'), ('docs/b.md', b'b\n'), ('.hidden', b'hid\n'), ('large.iso', bytes(60000000))):
        with open(f'{OUT}/local/{name}', 'wb') as f: f.write(data)
    if 'edit' in names:
        shutil.rmtree(f'{OUT}/Test Editor.app', ignore_errors=True)
        subprocess.run(['osacompile', '-o', f'{OUT}/Test Editor.app', '-e', EDITOR], check=True)
    failed = 0
    for i in range(0, len(names), 5):
        batch = [(n, play(n)) for n in names[i:i + 5]]
        for name, process in batch:
            try: said = process.communicate(timeout=70)[0]
            except subprocess.TimeoutExpired:
                process.kill()
                said = 'did not finish'
            good = process.returncode == 0
            wrong = tunnels_wrong(name) if good and name in TUNNELS else ''
            if wrong: good, said = False, wrong
            failed += not good
            print(f'{name}: {said.strip().splitlines()[-1] if good else "FAILED" + chr(10) + said}', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__': main()
