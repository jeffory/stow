# Stow

A file transfer client for macOS: FTP, FTPS, SFTP, S3 and WebDAV in one window, and SFTP
to EC2 instances through AWS Session Manager. Written in Blood with [PoraUI](https://porabuild.com/poraui).

## Run

Needs Blood 0.0.30 and Homebrew's curl, which Stow loads at run time. The curl that comes with
macOS cannot do SFTP.

    brew install curl
    make install

That builds `Stow.app` and puts it in `/Applications`; `make install APPDIR=~/Applications` puts it
elsewhere. `make uninstall` removes it and keeps your sites and passwords. `make run` opens it
without installing.

`STOW_LIBCURL` names another libcurl, `STOW_AWS` another `aws` command. `STOW_HOME` moves the settings, which are otherwise in
`~/.config/Stow`. Passwords are in the Keychain, under "Stow".

## Use

- Drag files between the panes, onto a folder, over another tab, or in from Finder.
- Paste a full address such as `sftp://me@example.com:2200/srv` into the Server field.
- For Nextcloud and the like, choose WebDAV and paste the whole address, such as
  `https://cloud.example.com/remote.php/dav/files/me`. `dav://` is unencrypted, `davs://` is not.
- To reach an EC2 instance without an open port, choose SFTP and turn on “Connect through AWS Session
  Manager”. See below.
- ⌘E opens the selected server files in your editor, which Stow asks for the first time. When you
  save, Stow asks before it uploads; “Not now” keeps the change under Editing in the sidebar.
- Double-click the top edge of the window to fill the screen, and again to go back.
- ⌘K lists every command with its shortcut.

| | |
|---|---|
| ⌘T, ⌘W, ⌘1…9, ⌃⇥ | New, close, choose and cycle tabs |
| ↩, ⌘↩ | Open; upload or download the selection |
| ⌘↑ or ⌫, ← → | Parent folder; switch pane |
| ⇧⌘N, F2, ⌘⌫ | New folder, rename, delete |
| ⌘E | Edit in another app |
| ⌘F, ⌘R, ⇧⌘. | Filter, refresh, hidden files |

## EC2 through Session Manager

    brew install awscli
    brew install --cask session-manager-plugin
    aws configure sso          # or however you normally log in to AWS

Enter the instance ID, and the AWS profile unless it is the default one. Without a private key, Stow
makes a temporary one and sends its public half through EC2 Instance Connect, which accepts it for a
minute; `ec2-user` is the user on Amazon Linux.

- You need the permissions `ssm:StartSession`, on the instance and on the document
  `AWS-StartPortForwardingSession`, and `ec2-instance-connect:SendSSHPublicKey` for temporary keys.
- The instance needs the SSM agent, a role that allows it, a running SSH server, and EC2 Instance
  Connect for temporary keys. The standard Amazon Linux 2023 image has all but the role.
- An app opened from Finder does not see variables set in your shell, such as `AWS_PROFILE`.

Tabs and transfers to the same instance share one session, which ends with the last of them.

## Limits

- An interrupted transfer starts over; there is no resume.
- S3 uploads and copies are single requests, which S3 caps at 5 GB. Renaming on S3 copies, then deletes.
- WebDAV signs in with a user name and password only, not through a web page. Redirects are not followed.
- Cancelling a WebDAV upload leaves a partial file on servers that do not discard it themselves.
- Before an edited file is uploaded, its size and date are compared with the server's. Some FTP and SFTP
  servers give dates to the minute, so a change of the same length within that minute goes unnoticed.
- Edited copies live in `Edits` beside the settings until you stop editing or quit. Copies with changes
  that were not uploaded go to the Trash.
- AWS limits a Session Manager session to about 1 MB/s. Transfers to the same instance share that, so
  running several at once is no faster. For large files, go through S3.
- If Stow crashes, a Session Manager session stays open until AWS ends it for being idle.
- Files cannot be dragged from one server straight to another.
- Symbolic links inside a transferred folder are skipped and counted.
- Known SSH hosts are Stow's own; `~/.ssh/known_hosts` is not read.

## Code

| | |
|---|---|
| `src/wire.blood`, `s3.blood`, `dav.blood`, `listing.blood` | Protocols, on libcurl |
| `src/ssm.blood` | SFTP through Session Manager: the AWS commands and what their errors mean |
| `src/worker.blood` | Requests and transfers, on worker threads |
| `src/app/` | State, rules, layout and drawing; `edit.blood` for editing in another app |
| `src/desk.blood` | The edited copies on disk |
| `src/engine.blood` | Connects window, workers, Keychain and Finder |
| `tools/icon.svg` | The app icon; `make` turns it into the one in the bundle |
| `native/` | C for libcurl and for running the AWS command line, Objective-C for Finder drops, title bar clicks, the Trash and the Dock |

## Test

    blood test                                        # the live tests do nothing without servers
    tools/servers.sh /tmp/stow-servers                # local FTP, FTPS, SFTP, S3 and WebDAV; needs python3
    STOW_AWS=$PWD/tools/fake_aws.py STOW_TEST_SERVERS=/tmp/stow-servers blood test --tag live
    blood build stow.e2e.main -o stow-e2e
    python3 tools/e2e.py /tmp/stow-servers /tmp/stow-e2e-out ./stow-e2e
    tools/servers.sh /tmp/stow-servers stop

`tools/fake_aws.py` stands in for the AWS command line, so none of this touches AWS.
