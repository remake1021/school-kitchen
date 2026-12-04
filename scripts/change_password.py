#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""웹 잠금 비밀번호 교체 — GitHub Actions '비밀번호 변경' 워크플로의 본체.

무엇을 하는가
 1. NEW_PASSWORD 와 NEW_PASSWORD_CONFIRM 이 같은지 확인한다(다르면 즉시 실패).
 2. OLD_PASSWORD 로 index.html 의 암호문(AES-256-GCM · PBKDF2-SHA256)을 푼다(틀리면 즉시 실패).
 3. 같은 salt·iter, 새 iv 로 NEW_PASSWORD 로 다시 암호화해 index.html 의 `var ENC = {...};`
    한 줄만 바꾼다(화면·CSS·앱 스크립트는 한 글자도 바뀌지 않는다).
    덮어쓰기 직전의 index.html 은 `.backup/index_YYYYMMDD_HHMMSS.html` 로 백업한다(최대 10개 순환).
 4. 새 파일을 다시 풀어 ①새 비밀번호로 열림 ②예전 비밀번호로는 안 열림 ③자료가 한 건도 줄지 않음
    을 확인한다. 하나라도 어긋나면 index.html 을 건드리지 않고 실패한다.
 5. 커밋·푸시는 이 스크립트가 하지 않는다. 워크플로가 ①여기서 파일을 바꾸고 ②SITE_PASSWORD 시크릿을
    새 값으로 맞춘 뒤 ③마지막에 커밋·푸시한다(푸시 전까지는 저장소가 그대로라 되돌리기 쉽다).

모드
  --check   확인만 한다(파일을 쓰지 않는다). 입력·기존 비밀번호가 맞는지 먼저 보고 싶을 때.
  (기본)    확인 + index.html 재암호화(백업 포함, 커밋은 하지 않음).

비밀번호를 넘기는 두 가지 방법 (값 자체는 명령줄 인자로 받지 않는다)
  ① 파일: --old-file <경로> --new-file <경로> --confirm-file <경로>
     → 워크플로는 이것을 쓴다. Actions 는 각 단계의 env 값을 로그에 그대로 찍기 때문에,
       값이 env 에 있으면(마스킹 전 첫 단계에서) public 저장소 로그에 드러난다.
  ② 환경변수(로컬 시험용): OLD_PASSWORD, NEW_PASSWORD, NEW_PASSWORD_CONFIRM

규칙
 - 비밀번호는 어떤 경우에도 화면에 찍지 않는다.
 - salt 를 그대로 두므로 열쇠 유도 규칙은 그대로이고, 이미 열어 둔 기기의 자동 잠금 해제 열쇠
   (localStorage `sk_kitchen_auth`)는 새 암호문과 맞지 않아 스스로 지워진 뒤 다시 잠긴다.
   → 비밀번호를 바꾸면 예전에 열었던 폰도 새로고침·재접속 때 새 비밀번호를 묻는다.

종료 코드
  0  성공
  2  입력 오류(빈 값·확인 불일치·앞뒤 공백·너무 긴 값)
  3  기존 비밀번호 불일치
  4  index.html 형식 이상(ENC 를 못 찾음)
  5  백업 실패(권한·용량)
  6  재암호화 뒤 검증 실패(파일을 쓰지 않음)
"""
import base64
import datetime as dt
import gzip
import json
import os
import re
import shutil
import sys

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ENC_RE = re.compile(r"var ENC = \{ver:'([^']*)', iter:(\d+), salt:'([^']*)', iv:'([^']*)', ct:'([^']*)'\};")
BACKUP_DIR = '.backup'
BACKUP_KEEP = 10
BACKUP_RE = re.compile(r'^index_(\d{8}_\d{6})(?:_\d{2})?\.html$')
MAX_PW_LEN = 128
KST = dt.timezone(dt.timedelta(hours=9))


def die(code, msg):
    print('✗ ' + msg, file=sys.stderr)
    sys.exit(code)


def ok(msg):
    print('✓ ' + msg, flush=True)


# ---------------------------------------------------------------- 암호
def derive_key(password, salt, iterations):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=iterations).derive(password.encode('utf-8'))


def read_enc(html):
    m = ENC_RE.search(html)
    if not m:
        die(4, 'index.html 에서 `var ENC = {...};` 를 찾지 못했습니다 (형식이 바뀌었는지 확인하세요).')
    return {'ver': m.group(1), 'iter': int(m.group(2)), 'salt': m.group(3),
            'iv': m.group(4), 'ct': m.group(5), 'span': (m.start(), m.end())}


def open_with(html, enc, password):
    """비밀번호로 ENC 를 풀어 (자료, 열쇠) 를 돌려준다. 틀리면 None."""
    key = derive_key(password, base64.b64decode(enc['salt']), enc['iter'])
    try:
        plain = AESGCM(key).decrypt(base64.b64decode(enc['iv']), base64.b64decode(enc['ct']), None)
        return json.loads(gzip.decompress(plain).decode('utf-8')), key
    except Exception:            # noqa: BLE001  (InvalidTag = 비밀번호 불일치)
        return None, None


def reseal(html, enc, data, password):
    """같은 salt·iter, 새 iv 로 다시 암호화해 index.html 문자열을 돌려준다."""
    key = derive_key(password, base64.b64decode(enc['salt']), enc['iter'])
    plain = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    packed = gzip.compress(plain, 9)
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, packed, None)
    new_enc = ("var ENC = {ver:'%s', iter:%d, salt:'%s', iv:'%s', ct:'%s'};"
               % (enc['ver'], enc['iter'], enc['salt'],
                  base64.b64encode(iv).decode('ascii'), base64.b64encode(ct).decode('ascii')))
    a, b = enc['span']
    return html[:a] + new_enc + html[b:]


# ---------------------------------------------------------------- 백업
def prune_backups(folder, keep, protect=None):
    names = [n for n in os.listdir(folder) if BACKUP_RE.match(n)]
    names.sort(key=lambda n: (BACKUP_RE.match(n).group(1), n))
    excess = len(names) - keep
    removed = []
    for n in names:
        if len(removed) >= excess:
            break
        fpath = os.path.join(folder, n)
        if protect and os.path.abspath(fpath) == os.path.abspath(protect):
            continue
        os.remove(fpath)
        removed.append(n)
    return removed


def backup_index(index_path, folder=BACKUP_DIR, keep=BACKUP_KEEP):
    if not os.path.isfile(index_path):
        return None
    os.makedirs(folder, exist_ok=True)
    stamp = dt.datetime.now(KST).strftime('%Y%m%d_%H%M%S')
    dst = os.path.join(folder, 'index_%s.html' % stamp)
    n = 1
    while os.path.exists(dst):
        dst = os.path.join(folder, 'index_%s_%02d.html' % (stamp, n))
        n += 1
    shutil.copy2(index_path, dst)
    prune_backups(folder, keep, protect=dst)
    return dst


# ---------------------------------------------------------------- 입력 확인
def parse_args():
    opts = {'check': False, 'old_file': '', 'new_file': '', 'confirm_file': ''}
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a == '--check':
            opts['check'] = True
            i += 1
        elif a in ('--old-file', '--new-file', '--confirm-file'):
            if i + 1 >= len(args):
                die(2, '%s 뒤에 파일 경로가 필요합니다.' % a)
            opts[a[2:].replace('-', '_')] = args[i + 1]
            i += 2
        else:
            die(2, '알 수 없는 인자입니다: %s (--check / --old-file / --new-file / --confirm-file)' % a)
    return opts


def _read_file(path, label):
    if not path:
        return ''
    if not os.path.isfile(path):
        die(2, '%s 파일을 찾지 못했습니다.' % label)
    with open(path, encoding='utf-8') as f:
        return f.read()


def read_inputs(opts):
    old = _read_file(opts['old_file'], '기존 비밀번호') or os.environ.get('OLD_PASSWORD', '')
    new = _read_file(opts['new_file'], '새 비밀번호') or os.environ.get('NEW_PASSWORD', '')
    confirm = _read_file(opts['confirm_file'], '새 비밀번호 확인') or os.environ.get('NEW_PASSWORD_CONFIRM', '')
    if not old:
        die(2, '기존 비밀번호(old_password)가 비어 있습니다.')
    if not new:
        die(2, '새 비밀번호(new_password)가 비어 있습니다.')
    if not confirm:
        die(2, '새 비밀번호 확인(new_password_confirm)이 비어 있습니다.')
    if new != confirm:
        die(2, '새 비밀번호와 확인이 서로 다릅니다. 다시 입력해 주세요. (두 칸이 같은지 확인)')
    for name, v in (('기존 비밀번호', old), ('새 비밀번호', new)):
        if v != v.strip():
            die(2, '%s 앞뒤에 공백이 있습니다. 공백까지 비밀번호의 일부이므로 지우고 다시 입력해 주세요.' % name)
        if len(v) > MAX_PW_LEN:
            die(2, '%s가 너무 깁니다(%d자). %d자 이하로 정해 주세요.' % (name, len(v), MAX_PW_LEN))
        if any(ord(c) < 32 for c in v):
            die(2, '%s에 줄바꿈·탭 같은 제어문자가 들어 있습니다.' % name)
    return old, new


def main():
    opts = parse_args()
    check_only = opts['check']
    index_path = 'index.html'
    old, new = read_inputs(opts)
    ok('입력 확인: 새 비밀번호 두 칸이 같습니다.')

    if not os.path.isfile(index_path):
        die(4, '%s 가 없습니다. 저장소 최상위에서 실행하세요.' % index_path)
    html = open(index_path, encoding='utf-8').read()
    enc = read_enc(html)
    ok('index.html 암호문 확인 (PBKDF2-SHA256 %d회, salt 그대로 사용)' % enc['iter'])

    before, _ = open_with(html, enc, old)
    if before is None:
        die(3, '기존 비밀번호가 올바르지 않습니다 (index.html 을 풀지 못했습니다). '
               '지금 웹에서 쓰는 비밀번호와 같은지 확인해 주세요.')
    ok('기존 비밀번호로 열림 — 학교·기관 %d곳' % len(before.get('schools', [])))

    if new == old:
        print('· 새 비밀번호가 기존과 같습니다 — 비밀번호는 그대로 두고 암호문(iv)만 새로 만듭니다.')

    if check_only:
        ok('--check 통과: 입력·기존 비밀번호 모두 정상입니다. (파일은 바꾸지 않았습니다)')
        return 0

    new_html = reseal(html, enc, before, new)

    # 재암호화 뒤 검증 — 새 비밀번호로 열리고, 예전 비밀번호로는 안 열리고, 자료가 그대로인지
    new_enc = read_enc(new_html)
    if (new_enc['salt'], new_enc['iter'], new_enc['ver']) != (enc['salt'], enc['iter'], enc['ver']) \
            or new_enc['iv'] == enc['iv']:
        die(6, '재암호화 형식이 어긋났습니다(salt·iter·ver 유지, iv 새 값) — 파일을 쓰지 않았습니다.')
    after, _ = open_with(new_html, new_enc, new)
    if after is None:
        die(6, '새 비밀번호로 다시 풀리지 않습니다 — 파일을 쓰지 않았습니다.')
    if after != before:
        die(6, '재암호화 뒤 자료가 달라졌습니다 — 파일을 쓰지 않았습니다.')
    if open_with(new_html, new_enc, old)[0] is not None and new != old:
        die(6, '예전 비밀번호로도 열려 버립니다 — 파일을 쓰지 않았습니다.')
    ok('새 비밀번호로 열림 · 예전 비밀번호로는 잠김 · 자료 %d곳 그대로' % len(after.get('schools', [])))

    bak = backup_index(index_path)
    if bak is None:
        die(5, '백업하지 못했습니다 — index.html 을 그대로 두었습니다.')
    ok('직전 파일 백업: %s' % bak)

    tmp = index_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(new_html)
    os.replace(tmp, index_path)
    ok('index.html 재암호화 완료 (%d → %d 바이트, 암호문 한 줄만 교체)' % (len(html), len(new_html)))
    print('· 커밋·푸시와 SITE_PASSWORD 시크릿 갱신은 워크플로가 이어서 합니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
