#!/usr/bin/python3
"""Issue a code for the existing X-024 test owner in an interactive VM terminal."""

from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import sys
import termios
import tty
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID


COMMAND = '/usr/local/bin/quokka-issue-x024-otp'
ACCOUNT_FILE = Path('/etc/quokka-owner-result/x024-otp-account.json')
APPROVED_ACCOUNT_FILE = ACCOUNT_FILE.with_name('x024-otp-approved-account.json')
PROJECT_ENV = Path('/home/spai1318/ad-project/quokka-ai-project/.env')
AUTH_ORIGIN = 'https://dqigijwlalqspzffvrfh.supabase.co'
TEST_EMAIL_PATTERN = re.compile(r'quokka-pr66-smoke-[0-9a-f]{16}@example\.com')
DISPLAY_SECONDS = 45
RSA_SIZE = 256
OAEP = ('-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256',
        '-pkeyopt', 'rsa_mgf1_md:sha256')


class CommandError(Exception):
    """These fixed messages may go to stderr without revealing Auth data."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, url):
        return None


def auth_request(path, headers, payload=None):
    message = None if payload is None else json.dumps(payload).encode('utf-8')
    request = Request(AUTH_ORIGIN + path, data=message,
                      headers={'Accept': 'application/json', 'Content-Type': 'application/json', **headers})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=10) as reply:
            data = reply.read(65537)
        if len(data) > 65536:
            raise CommandError('인증 응답 크기가 예상 범위를 벗어났습니다.')
        result = json.loads(data) if data else {}
        if not isinstance(result, dict):
            raise CommandError('인증 응답을 확인할 수 없습니다.')
        return result
    except HTTPError as error:
        status = error.code
        error.close()
        raise CommandError(f'개발 인증 서비스가 요청을 처리하지 못했습니다 (HTTP {status}).') from None
    except (URLError, OSError, ValueError):
        raise CommandError('개발 인증 서비스 연결 또는 응답을 확인할 수 없습니다.') from None


def read_identity(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'r', encoding='utf-8') as file:
            metadata = os.fstat(file.fileno())
            if (not stat.S_ISREG(metadata.st_mode)
                    or (metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode)) != (0, 0, 0o600)):
                raise CommandError('발표용 계정 파일의 소유권과 권한을 확인해 주세요.')
            data = json.load(file)
    except (OSError, ValueError):
        raise CommandError('발표용 계정 파일을 읽을 수 없습니다.') from None
    if not isinstance(data, dict):
        raise CommandError('발표용 테스트 계정 설정이 일치하지 않습니다.')
    user_id = data.get('user_id')
    email = data.get('email')
    if not isinstance(user_id, str) or not isinstance(email, str) or not TEST_EMAIL_PATTERN.fullmatch(email):
        raise CommandError('발표용 테스트 계정 설정이 일치하지 않습니다.')
    try:
        return str(UUID(user_id)), email
    except ValueError:
        raise CommandError('발표용 테스트 계정 설정이 일치하지 않습니다.') from None


def read_account():
    identity = read_identity(ACCOUNT_FILE)
    if identity != read_identity(APPROVED_ACCOUNT_FILE):
        raise CommandError('발표용 계정 UUID 또는 이메일이 승인 기록과 일치하지 않습니다.')
    return identity


def admin_headers():
    values = {}
    for line in PROJECT_ENV.read_text(encoding='utf-8').splitlines():
        name, separator, value = line.strip().removeprefix('export ').partition('=')
        if separator and name.strip() in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY'):
            values[name.strip()] = value.strip().strip('"').strip("'")
    key = values.get('SUPABASE_SECRET_KEY', '')
    if values.get('SUPABASE_URL', '').rstrip('/') != AUTH_ORIGIN or not re.fullmatch(r'sb_secret_[A-Za-z0-9_-]+', key):
        raise CommandError('지정 개발 프로젝트의 인증 설정을 확인할 수 없습니다.')
    return {'apikey': key}


def verify_existing_account(user_id, email, headers):
    account = auth_request('/auth/v1/admin/users/' + user_id, headers)
    if (account.get('id') != user_id or account.get('email') != email or not account.get('email_confirmed_at')
            or account.get('role') != 'authenticated' or (account.get('app_metadata') or {}).get('provider') != 'email'):
        raise CommandError('기존에 확인된 발표용 테스트 점주 계정과 일치하지 않습니다.')


def issue_code(user_id, email, headers):
    verify_existing_account(user_id, email, headers)
    # This Admin endpoint does not send mail. Recovery requires a pre-existing user;
    # the current frontend accepts its digits through the existing email OTP verifier.
    reply = auth_request('/auth/v1/admin/generate_link', headers, {'type': 'recovery', 'email': email})
    account = reply.get('user', reply)
    properties = reply.get('properties', reply)
    code = properties.get('email_otp')
    if account.get('id') != user_id or not isinstance(code, str) or not re.fullmatch(r'[0-9]{6,10}', code):
        raise CommandError('발급 응답에서 이 계정의 일회용 코드를 확인할 수 없습니다.')
    return code.encode('ascii')


def run_private(program, arguments, data=None, pass_fds=()):
    try:
        run = subprocess.run([program, *arguments], input=data, stdin=subprocess.DEVNULL if data is None else None,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=pass_fds, timeout=28)
    except (OSError, subprocess.TimeoutExpired):
        raise CommandError('코드 발급용 보안 전달을 완료하지 못했습니다.') from None
    if run.returncode:
        raise CommandError('코드 발급용 보안 전달이 실패했습니다. 개발 VM의 sudo와 인증 설정을 확인해 주세요.')
    return run.stdout


@contextmanager
def key_as_fd(key):
    fd = os.memfd_create('x024-otp-key', os.MFD_CLOEXEC)
    try:
        with os.fdopen(os.dup(fd), 'wb') as file:
            file.write(key)
        os.lseek(fd, 0, os.SEEK_SET)
        yield fd
    finally:
        os.close(fd)


def encrypt_code(public_key):
    if len(public_key) != 294:
        raise CommandError('일회용 암호화 키를 확인할 수 없습니다.')
    with key_as_fd(public_key) as fd:
        key_args = ('-pubin', '-keyform', 'DER', '-inkey', f'/proc/self/fd/{fd}')
        # Check that the caller's public key can encrypt before issuing a code.
        run_private('/usr/bin/openssl', ('pkeyutl', '-encrypt', *key_args, *OAEP), b'check', (fd,))
        user_id, email = read_account()
        code = issue_code(user_id, email, admin_headers())
        sealed = run_private('/usr/bin/openssl', ('pkeyutl', '-encrypt', *key_args, *OAEP), code, (fd,))
    if len(sealed) != RSA_SIZE:
        raise CommandError('일회용 암호문 형식을 확인할 수 없습니다.')
    return sealed


def obtain_code():
    private_key = run_private('/usr/bin/openssl', ('genpkey', '-quiet', '-algorithm', 'RSA',
                                                  '-pkeyopt', 'rsa_keygen_bits:2048'))
    public_key = run_private('/usr/bin/openssl', ('pkey', '-pubout', '-outform', 'DER'), private_key)
    # Only ciphertext crosses sudo, including when sudo I/O logging is enabled.
    sealed = run_private('/usr/bin/sudo', ('-n', '--', COMMAND, '--sealed'), public_key)
    if len(sealed) != RSA_SIZE:
        raise CommandError('발급된 코드의 암호문을 확인할 수 없습니다.')
    with key_as_fd(private_key) as fd:
        code = run_private('/usr/bin/openssl', ('pkeyutl', '-decrypt', '-inkey', f'/proc/self/fd/{fd}', *OAEP),
                           sealed, (fd,))
    if not re.fullmatch(rb'[0-9]{6,10}', code):
        raise CommandError('복호화한 코드의 형식을 확인할 수 없습니다.')
    return code


def begin_terminal():
    if os.geteuid() == 0 or not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get('TERM') in (None, '', 'dumb'):
        raise CommandError('개발 VM의 대화형 터미널에서 sudo 없이 실행해 주세요.')
    fd = os.open('/dev/tty', os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    if os.tcgetpgrp(fd) != os.getpgrp():
        os.close(fd)
        raise CommandError('현재 터미널에서 명령을 포그라운드로 실행해 주세요.')
    return fd


def confirm_private_terminal(fd):
    previous = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        os.write(fd, ('터미널 녹화·로깅 또는 화면 공유·녹화 중에는 코드를 발급할 수 없습니다.\r\n'
                      '둘 다 꺼져 있으면 Enter를 누르세요. 다른 키를 누르면 취소합니다.\r\n').encode())
        if os.read(fd, 1) not in (b'\r', b'\n'):
            raise CommandError('일회용 코드 발급을 취소했습니다.')
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, previous)


def display_code(fd, code):
    previous = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        os.write(fd, b'\x1b[?1049h\x1b[2J\x1b[H')
        os.write(fd, 'X-024 발표용 테스트 점주 일회용 코드\r\n\r\n'.encode() + code +
                 f'\r\n\r\nEnter를 누르거나 {DISPLAY_SECONDS}초가 지나면 화면에서 지워집니다.\r\n'.encode())
        if select.select([fd], [], [], DISPLAY_SECONDS)[0]:
            os.read(fd, 64)
    finally:
        with suppress(OSError):
            os.write(fd, b'\x1b[2J\x1b[H\x1b[?1049l')
        with suppress(OSError, termios.error):
            termios.tcsetattr(fd, termios.TCSANOW, previous)


def main(arguments):
    if arguments == ['--sealed'] and os.geteuid() == 0 and not sys.stdin.isatty():
        sys.stdout.buffer.write(encrypt_code(sys.stdin.buffer.read(513)))
        return
    if arguments == ['--check-account'] and os.geteuid() == 0:
        user_id, email = read_account()
        verify_existing_account(user_id, email, admin_headers())
        print('발표용 테스트 점주 계정 확인 완료. 코드는 발급하지 않았습니다.')
        return
    if arguments:
        raise CommandError(f'사용법: {Path(COMMAND).name}')
    fd = begin_terminal()
    try:
        confirm_private_terminal(fd)
        display_code(fd, obtain_code())
    finally:
        os.close(fd)


def interrupted(_number, _frame):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main(sys.argv[1:])
    except CommandError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:
        print('일회용 코드 발급을 완료하지 못했습니다.', file=sys.stderr)
        sys.exit(1)
