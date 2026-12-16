#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주방기구 내용연수 조회 웹(school-kitchen) 2주 주기 자동 최신화.

동작
 1. index.html 안의 암호문(AES-256-GCM · PBKDF2-SHA256)을 SITE_PASSWORD 로 풀어
    gzip 해제하고 RAW(JSON) 를 꺼낸다. 페이지에 있는 salt·iter 를 그대로 쓰므로
    이미 열어 둔 기기의 자동 잠금 해제 열쇠가 그대로 유지된다.
 2. 공공데이터포털 조달청_나라장터쇼핑몰 품목정보 서비스(15129471, inqryPrdctDiv=1)에서
    '기존 기준일 - WINDOW_DAYS ~ 오늘' 구간의 서울·경기·부산 12개 물품분류 납품요구를
    DATA_GO_KR_KEY 로 조회한다(기본 14일 겹쳐 조회).
 3. 기존 RAW 의 학교·품목 이력 구조에 중복 없이 병합하고 집계값을 갱신한다.
    (기존 화면 코드·교명 변경표·폐교표·점심시간·저작권 표기 등은 그대로 둔다)
 4. 덮어쓰기 직전의 index.html 을 `.backup/index_YYYYMMDD_HHMMSS.html` 로 한 벌 복사해 둔다
    (최대 10개 순환 — 11개째가 되면 이름(시각)이 가장 오래된 것부터 지운다).
    백업도 index.html 과 같은 AES-256-GCM 암호문이라 평문 데이터는 드러나지 않는다.
    (저장소가 public 이라 GitHub 파일 목록·직접 주소로는 받을 수 있고 GitHub Pages 도
     폴더 목록은 404 지만 정확한 파일 경로는 내려 준다. 화면·링크에는 노출되지 않는다.)
 5. 새 iv 로만 다시 암호화해 index.html 의 `var ENC = {...};` 한 줄만 바꾼다.
    → 화면·스크립트·CSS 는 한 글자도 바뀌지 않고, 평문 데이터·API 키는 저장소에 남지 않는다.

사용
  SITE_PASSWORD=... DATA_GO_KR_KEY=... python3 scripts/update_data.py [--days 14] [--dry-run]

종료 코드
  0  정상(변경 있음/없음 모두). 변경 없으면 index.html 을 건드리지 않는다.
  2  설정 오류(SITE_PASSWORD·DATA_GO_KR_KEY 없음, index.html 형식 이상)
  3  수집 실패(API 오류·한도 초과) → 파일을 쓰지 않는다.
  4  재암호화 뒤 검증 실패(학교·이력이 줄어듦 등) → 사람이 확인해야 한다.
  5  백업 실패(권한·용량) → index.html 을 덮어쓰지 않고 멈춘다.
  6  --audit 점검에서 학교 정보·교명 연결의 지역 불일치를 찾음.
"""
import argparse
import base64
import datetime as dt
import gzip
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schoolname import school_name, split_name, is_fake_school, OFFICE as OFFICE_RE  # noqa: E402

BASE = 'https://apis.data.go.kr/1230000/at/ShoppingMallPrdctInfoService/getSpcifyPrdlstPrcureInfoList'
REGIONS = ['서울특별시', '경기도', '부산광역시']
CODES = ['48101511', '48101517', '48101530', '48101536', '48101595', '48101597',
         '48101615', '48101809', '48101818', '48102095', '48102097', '56121402']
CATS = [('oven', '오븐'), ('dw', '식기세척기'), ('rice', '취반기'), ('pot', '국솥'), ('ster', '소독기'),
        ('serve', '배식대'), ('work', '작업대'), ('grill', '부침기'), ('multi', '만능조리기'),
        ('gas', '취사용가스버너'), ('stool', '스툴')]
CIDX = {k: i for i, (k, _) in enumerate(CATS)}
CODE2CAT = {'48101517': 'oven', '48101536': 'oven', '48101615': 'dw', '48101530': 'rice',
            '48101809': 'pot', '48101818': 'ster', '48102097': 'serve', '48102095': 'work',
            '48101511': 'grill', '48101595': 'multi', '48101597': 'gas', '56121402': 'stool'}
KEEP_DIV = {'교육기관', '기타기관'}
BARE = {'서울특별시', '경기도', '부산광역시'}
# 시·도 → 나이스 시도교육청 코드 (meta[5]). 학교 정보가 다른 시·도 학교로 붙는 것을 막는 점검에 쓴다.
SIDO_ATPT = {'서울특별시': 'B10', '경기도': 'J10', '부산광역시': 'C10'}
# 행정구역 개편으로 갈라진 옛 이름을 현재 이름으로 합친다 (work/build_data_sg.py 와 동일)
CITY_FIX = {'경기도 여주군': '경기도 여주시', '경기도 포천군': '경기도 포천시'}
ENC_RE = re.compile(r"var ENC = \{ver:'([^']*)', iter:(\d+), salt:'([^']*)', iv:'([^']*)', ct:'([^']*)'\};")
MAX_RANGE_DAYS = 330          # API 조회기간 상한(12개월)보다 여유 있게
KST = dt.timezone(dt.timedelta(hours=9))

# -------- 학교 이름 정규화(약칭·표기 차이 → 정식 교명)
# 나라장터 계약명에는 '산마루초', '동여중', '중대부고'처럼 학교 이름이 줄어든 채 들어오고,
# 수요기관 지역도 통합교육지원청 소재지(예: 구리남양주교육지원청 → 남양주시)로 적히는 일이 많다.
# 아래 규칙으로 정식 교명·실제 학교로 합쳐 같은 학교가 두 항목으로 갈라지지 않게 한다.
ALIAS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'school_alias.json')


def load_alias():
    try:
        raw = json.load(open(ALIAS_PATH, encoding='utf-8'))
    except (OSError, ValueError):
        return {}, {}
    return raw.get('city') or {}, raw.get('name') or {}


ALIAS_CITY, ALIAS_NAME = load_alias()

# -------- 학교 좌표(위도·경도) — 새로 생긴 학교에 붙인다
# 학교알리미·나이스의 주소가 아니라 '전국초중등학교위치표준데이터'(한국교육시설안전원)의
# 위도·경도이고, 이름|지역 키로 찾는다. 표에 없으면 좌표 없이 둔다(가까운 순에서 빠질 뿐).
COORD_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'school_coords.json')


def load_coords():
    try:
        raw = json.load(open(COORD_PATH, encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return raw.get('coord') or {}


COORDS = load_coords()


def lookup_coord(name, city):
    for key in ('%s|%s' % (name, city or ''), '%s|' % name):
        v = COORDS.get(key)
        if v:
            try:
                return [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                return None
    return None
LEVEL_FULL = {'초': '초등학교', '중': '중학교', '고': '고등학교'}
# 접미 약칭 (앞부분 유지, 끝만 바꾼다)
SUF_ABBR = [('초교', '초등학교'), ('여중', '여자중학교'), ('여고', '여자고등학교'),
            ('공고', '공업고등학교'), ('상고', '상업고등학교'), ('종고', '종합고등학교'),
            ('외고', '외국어고등학교'), ('예고', '예술고등학교'), ('체고', '체육고등학교'),
            ('과기고', '과학기술고등학교'), ('여상고', '여자상업고등학교'),
            ('여정보고', '여자정보고등학교'), ('정산고', '정보산업고등학교'),
            ('영고', '여자고등학교'), ('특수', '특수학교')]
# 계약명에 붙는 군더더기
NAME_PREF = ['신설학교', '신설교', '신설', '가칭:', '가칭', '물품조달요청-', '관급자재-', '구입-', '대-', '-']
# 통합교육지원청 관할 쌍 — 발주기관 소재지와 학교 소재지가 다르게 적히는 조합
OFFICE_PAIRS = [
    ('경기도 구리시', '경기도 남양주시'),
    ('경기도 광주시', '경기도 하남시'),
    ('경기도 화성시', '경기도 오산시'),
    ('경기도 동두천시', '경기도 양주시'),
    ('경기도 군포시', '경기도 의왕시'),
    ('경기도 안양시', '경기도 과천시'),
    ('서울특별시 성북구', '서울특별시 강북구'),
    ('서울특별시 강서구', '서울특별시 양천구'),
    ('서울특별시 동작구', '서울특별시 관악구'),
    ('서울특별시 영등포구', '서울특별시 구로구'),
    ('서울특별시 동대문구', '서울특별시 중랑구'),
    ('부산광역시 동래구', '부산광역시 금정구'),
    ('부산광역시 해운대구', '부산광역시 기장군'),
]
OFFICE = {}
for _a, _b in OFFICE_PAIRS:
    OFFICE.setdefault(_a, set()).add(_b)
    OFFICE.setdefault(_b, set()).add(_a)


def _nz(s):
    return re.sub(r'\s+', '', s or '')


def sido_of(region):
    """'경기도 용인시 수지구' → '경기도'. 시·도만 있으면 그대로."""
    return (region or '').split()[0] if (region or '').split() else ''


def city_key(region):
    """시·군·구 단위 지역 키. '경기도 용인시 수지구' → '경기도 용인시', '서울특별시' → '서울특별시'."""
    t = (region or '').split()
    if not t:
        return ''
    return t[0] + (' ' + t[1] if len(t) > 1 else '')


def region_prefixed_elsewhere(name, city, cities, own_city=None):
    """학교 이름 앞에 **다른** 시·군·구 이름이 붙은 경우(예: '김포나진초등학교'·'고양한내초등학교').

    같은 시·도에 그 이름이 하나뿐이라는 이유로 다른 지역 계약을 합치면 동명이교를 잘못 붙인다.
    (예: 부천 발주 '나진초' → 김포나진초등학교로 합침) 그래서 접두 지역이 다르면 합치지 않는다.
    `own_city`(그 학교가 실제로 있는 시·군·구)를 주면, 접두가 **자기 지역**인 이름은 '다른 지역'으로
    보지 않는다 — 양주도담학교(양주시)에 의정부 발주 계약이 붙어도 같은 학교다.
    """
    nm = _nz(name)
    sido = sido_of(city)
    here = city_key(city)
    own = city_key(own_city) if own_city else ''
    for c in cities or []:
        if sido_of(c) != sido:
            continue
        tok = (c.split() + [''])[1]
        base = tok[:-1] if tok.endswith(('시', '군', '구')) else tok
        if not base or len(base) < 2:
            continue
        if c == here or c == own:
            continue
        if nm.startswith(base) and len(nm) > len(base) + 2:
            return True
    return False


def _strip_pref(nm):
    for p in NAME_PREF:
        if nm.startswith(p) and len(nm) > len(p) + 1:
            return nm[len(p):]
    return nm


def expand_abbr(nm):
    """'동여중'→'동여자중학교', '중대부고'→'중앙대학교사범대학부속고등학교' 처럼 정식 교명으로 편다."""
    b = _strip_pref(nm)
    m = re.match(r'^(.*?)(사대)?부(고|중|초)(등학교)?$', b)
    if m:
        pre = m.group(1)
        uni = {'중대': '중앙대학교', '중앙대': '중앙대학교', '한대': '한양대학교', '한양대': '한양대학교',
               '고대': '고려대학교', '고려대': '고려대학교', '이대': '이화여자대학교',
               '이화여대': '이화여자대학교', '홍대': '홍익대학교', '홍익대': '홍익대학교',
               '건대': '건국대학교', '건국대': '건국대학교', '동대': '동국대학교',
               '동국대': '동국대학교', '상명대': '상명대학교', '단국대': '단국대학교'}
        if pre in uni:
            return uni[pre] + '사범대학부속' + LEVEL_FULL[m.group(3)]
    for a, c in SUF_ABBR:
        if b.endswith(a) and len(b) > len(a):
            return b[:-len(a)] + c
    _core, typ, suf = split_name(b)
    if suf in LEVEL_FULL:
        return b[:-len(suf)] + LEVEL_FULL[suf]
    return b


def canonical_name(name, city, cities=None):
    """계약에서 뽑은 학교 이름 → 정식 교명(별칭표 우선, 없으면 약칭 확장).

    별칭표 `name`(지역 무관)은 다른 시·군·구 이름이 앞에 붙는 정식 교명으로 바꾸지 않는다.
    (예: 부천 계약 '나진초' → '김포나진초등학교' 로 바꾸면 김포 학교에 잘못 붙는다)
    지역까지 같은 `city` 별칭으로만 그런 표기를 바꾼다.
    """
    nm = (name or '').strip()
    if not nm:
        return nm
    hit = ALIAS_CITY.get(city + '|' + _nz(nm))
    if hit:
        return hit
    base = _strip_pref(nm)
    hit = ALIAS_NAME.get(_nz(base))
    if hit and not (cities and region_prefixed_elsewhere(hit, city, cities)):
        return hit
    return expand_abbr(nm)

# 직전 index.html 백업 — 최신화로 index.html 을 덮어쓸 때마다 1개, 최대 10개 순환
BACKUP_DIR = '.backup'
BACKUP_KEEP = 10
BACKUP_RE = re.compile(r'^index_(\d{8}_\d{6})(?:_\d{2})?\.html$')


# ---------------------------------------------------------------- 암호
def derive_key(password, salt, iterations):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=iterations).derive(password.encode('utf-8'))


def b64d(s):
    return base64.b64decode(s)


def b64e(b):
    return base64.b64encode(b).decode('ascii')


def decrypt_page(html, password):
    m = ENC_RE.search(html)
    if not m:
        raise SystemExit('index.html 에서 ENC 를 찾지 못했습니다 (형식이 바뀌었는지 확인하세요).')
    enc = {'ver': m.group(1), 'iter': int(m.group(2)), 'salt': m.group(3),
           'iv': m.group(4), 'ct': m.group(5), 'span': (m.start(), m.end())}
    key = derive_key(password, b64d(enc['salt']), enc['iter'])
    plain = AESGCM(key).decrypt(b64d(enc['iv']), b64d(enc['ct']), None)
    data = json.loads(gzip.decompress(plain).decode('utf-8'))
    return data, enc, key


# ---------------------------------------------------------------- 수집
def _call(key, params, timeout=90):
    q = dict(pageNo=1, numOfRows=999, inqryDiv=1, inqryPrdctDiv=1, type='json')
    q.update(params)
    url = BASE + '?' + urllib.parse.urlencode(dict(serviceKey=key, **q))
    last = ''
    for attempt in range(4):
        try:
            raw = urllib.request.urlopen(url, timeout=timeout).read().decode('utf-8', 'replace')
            body = json.loads(raw)['response']
            code = body['header']['resultCode']
            if code != '00':
                raise RuntimeError('code=%s %s' % (code, body['header']['resultMsg']))
            return body['body']
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RuntimeError('QUOTA_HTTP429')
            last = 'HTTP %s' % e.code
        except Exception as e:  # noqa: BLE001
            last = str(e)
            if 'code=22' in last or 'LIMIT' in last.upper() or 'QUOTA' in last.upper():
                raise RuntimeError('QUOTA: ' + last)
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError('FAILED: ' + last)


def fetch_window(api_key, start, end, max_calls):
    """(region, code) 별로 start~end 구간 납품요구를 모두 받아 items 리스트로 돌려준다."""
    items, calls = [], 0
    for reg in REGIONS:
        for code in CODES:
            page = 1
            got = 0
            while True:
                if calls >= max_calls:
                    raise RuntimeError('호출 한도(--max-calls %d)에 걸렸습니다.' % max_calls)
                body = _call(api_key, dict(inqryBgnDate=start, inqryEndDate=end,
                                           prdctClsfcNo=code, dminsttRgnNm=reg, pageNo=page))
                calls += 1
                total = int(body.get('totalCount') or 0)
                chunk = body.get('items') or []
                if isinstance(chunk, dict):
                    chunk = [chunk]
                items.extend(chunk)
                got += len(chunk)
                if got >= total or not chunk or page >= 60:
                    break
                page += 1
                time.sleep(0.1)
    return items, calls


def city_of(m):
    t = str(m or '').split()
    if not t:
        return ''
    if len(t) >= 2 and t[0] == t[1]:
        c = t[0]
    elif len(t) >= 2:
        c = t[0] + ' ' + t[1]
    else:
        c = t[0]
    return CITY_FIX.get(c, c)


def to_int(v):
    v = str(v or '').strip().replace(',', '')
    return int(v) if v.isdigit() else 0


def rows_from_items(items):
    """API items → 병합용 행. work/build_data_sg.py 의 load_rows 와 같은 규칙·중복 제거."""
    rows, seen, dropped = [], set(), 0
    for it in items:
        if it.get('dmndInsttDivNm') not in KEEP_DIV:
            dropped += 1
            continue
        cat = CODE2CAT.get(it.get('prdctClsfcNo'))
        if not cat:
            dropped += 1
            continue
        date = str(it.get('cntrctDlvrReqDate') or '').strip()
        if not re.fullmatch(r'\d{8}', date):
            dropped += 1
            continue
        k = (it.get('cntrctDlvrReqNo'), str(it.get('cntrctDlvrReqChgOrd') or '00'),
             str(it.get('prdctSno') or ''), it.get('dminsttCd'), it.get('prdctClsfcNo'))
        if k in seen:
            continue
        seen.add(k)
        sub = str(it.get('dtilPrdctClsfcNoNm') or '').strip()
        item = str(it.get('prdctIdntNoNm') or '').strip()
        if sub and item.startswith(sub + ', '):
            item = item[len(sub) + 2:]
        if len(item) > 180:
            item = item[:178] + '…'
        rows.append({
            'date': int(date), 'cat': cat,
            'sub': sub, 'item': item,
            'k': str(it.get('dminsttNm') or '').strip(),
            'contract': str(it.get('cntrctDlvrReqNm') or '').strip(),
            'corp': str(it.get('corpNm') or '').strip(),
            'unit': str(it.get('prdctUnit') or '').strip(),
            'qty': to_int(it.get('prdctQty')),
            'uprc': to_int(it.get('prdctUprc')),
            'amt': to_int(it.get('prdctAmt')),
            'm': str(it.get('dminsttRgnNm') or '').strip(),
            # 수요기관코드(dminsttCd) — 학교가 바뀌어도 같은 기관인지 잇는 데만 쓴다(아래 own_dcode 참고)
            'dcode': str(it.get('dminsttCd') or '').strip(),
        })
    return rows, dropped


def own_dcode(k, contract, dcode):
    """수요기관코드를 '이 학교가 직접 발주한 계약'일 때만 돌려준다.

    - 수요기관명이 교육청·교육지원청 같은 발주 대행기관이면 쓰지 않는다.
    - 계약명에서 뽑은 학교(school_name, schoolname.py 기존 규칙 그대로)가 수요기관명과
      같은 이름일 때만 인정한다. 계약명에 다른 학교 이름이 있으면 school_name 이 그 학교를
      돌려주므로 여기서 버려진다(다른 학교 계약에 이 코드가 옮겨 붙는 사고 방지).
    """
    dc = str(dcode or '').strip()
    if not dc:
        return ''
    k = str(k or '').strip()
    if not k or OFFICE_RE.search(k):
        return ''
    sn = school_name(k, contract)
    if not sn or _nz(sn) != _nz(k):
        return ''
    return dc


def link_renamed(data, old, new):
    """같은 수요기관코드의 학교 이름이 바뀌었을 때 옛 항목(old)을 새 항목(new)에 잇는다."""
    if old == new:
        return False
    rename = data.setdefault('rename', {})
    for k, v in list(rename.items()):
        try:
            if int(v) == old:
                rename[k] = new
        except (TypeError, ValueError):
            pass
    rename[str(old)] = new
    coord = data.get('coord') or []
    if old < len(coord) and new < len(coord):
        coord[old] = list(coord[new]) if coord[new] else None
    return True


# ---------------------------------------------------------------- 병합
def group_insert_pos(glist, date):
    """glist 는 날짜 내림차순. 새 묶음을 넣을 자리(같은 날짜 묶음 뒤)."""
    lo, hi = 0, len(glist)
    while lo < hi:
        mid = (lo + hi) // 2
        if glist[mid][0] >= date:
            lo = mid + 1
        else:
            hi = mid
    return lo


def merge(data, rows, verbose=True):
    subs, items = data['subs'], data['items']
    conts, corps, units = data['conts'], data['corps'], data['units']
    imaps = {}
    for name, table in (('subs', subs), ('items', items), ('conts', conts),
                        ('corps', corps), ('units', units)):
        imaps[name] = {v: i for i, v in enumerate(table)}
    schools, meta = data['schools'], data.setdefault('meta', [])
    coord = data.setdefault('coord', [])     # schools 와 같은 길이를 유지한다(없으면 null)
    if len(coord) < len(schools):
        coord.extend([None] * (len(schools) - len(coord)))

    # 기구명(보냉고·문서고·체육창고 …)이 학교로 들어온 항목 정리 — 실제 학교 이름과 대조
    real_cores = {split_name(s[0])[0] for s in schools if s[0].endswith(('학교', '유치원'))}
    phony = []
    for s in schools:
        if s[6] and is_fake_school(s[0], real_cores):
            s[6] = 0                 # 학교 목록/학교만 필터에서 뺀다(자료는 기관으로 남김)
            phony.append(s[0])
    if phony and verbose:
        print('  · 기구명이 학교로 들어온 항목 %d개를 기관으로 내랐습니다: %s' % (
            len(phony), ', '.join(sorted(set(phony))[:8])), flush=True)

    def idx(name, table, v):
        imap = imaps[name]
        i = imap.get(v)
        if i is None:
            i = len(table)
            table.append(v)
            imap[v] = i
        return i

    # 학교 찾기 색인: (핵심이름, 학교급, 시군구) → 인덱스
    sidx, by_ct = {}, {}
    for i, s in enumerate(schools):
        core, typ, _ = split_name(s[0])
        sidx.setdefault((core, typ, s[1]), i)
        by_ct.setdefault((core, typ), []).append(i)

    keys_cache, gmap_cache = {}, {}
    touched = {}          # 학교 인덱스 → [새 행 수, 가장 늦은 날짜]

    def line_keys(i, c, glist):
        kk = keys_cache.get((i, c))
        if kk is None:
            kk = set()
            for g in glist:
                d, con = g[0], g[1]
                for l in g[2]:
                    kk.add((d, con, l[0], l[1], l[2], l[3], l[4], l[5]))
            keys_cache[(i, c)] = kk
        return kk

    def group_map(i, c, glist):
        gm = gmap_cache.get((i, c))
        if gm is None:
            gm = {}
            for g in glist:
                gm.setdefault((g[0], g[1]), g)
            gmap_cache[(i, c)] = gm
        return gm

    def find_school(nm, m, date):
        core, typ, _ = split_name(nm)
        city = city_of(m)
        i = sidx.get((core, typ, city))
        if i is not None:
            return i
        cands = by_ct.get((core, typ), [])
        if city in BARE:
            solid = [j for j in cands if schools[j][1] not in BARE]
            if solid:
                return max(solid, key=lambda j: schools[j][4])
        else:
            sido = city.split(' ')[0] if city else ''
            vague = [j for j in cands if schools[j][1] == sido]
            if len(vague) == 1:
                # 시·도만 적혀 있던 학교 → 이번에 확인된 시·군·구로 확정해 같은 학교로 합친다
                j = vague[0]
                old = (core, typ, schools[j][1])
                schools[j][1] = city
                schools[j][2] = m or schools[j][2]
                sidx.pop(old, None)
                sidx[(core, typ, city)] = j
                if city not in data['cities']:
                    data['cities'].append(city)
                    data['cities'].sort()
                return j
            near = [j for j in cands if schools[j][1] in OFFICE.get(city, set())]
            if len(near) == 1:
                if verbose:
                    print('  ~ 발주기관 소재지 차이로 같은 학교에 합침:', nm, '/', city,
                          '→', schools[near[0]][0], '/', schools[near[0]][1], flush=True)
                return near[0]
            same_sido = [j for j in cands if schools[j][1].split(' ')[0] == sido]
            if len(same_sido) == 1:
                j0 = same_sido[0]
                # 이름 앞에 다른 시·군·구가 붙은 학교(예: 김포나진초등학교)는 발주기관만 다른
                # 같은 학교인지 확인할 수 없으므로 합치지 않고 새 항목으로 둔다(동명이교 오매칭 방지).
                if region_prefixed_elsewhere(schools[j0][0], city, data['cities'], schools[j0][1]):
                    if verbose:
                        print('  ! 지역 접두가 달라 합치지 않음:', nm, '/', city,
                              '→', schools[j0][0], '/', schools[j0][1], flush=True)
                else:
                    if verbose:
                        print('  ~ 시·도 안에 같은 이름 학교가 하나뿐 → 합침:', nm, '/', city,
                              '→', schools[j0][0], '/', schools[j0][1], flush=True)
                    return j0
        # 새 학교
        names = [n for _, n in CATS]
        kind = 1 if (typ in ('초', '중', '고', '유', '분') or nm.endswith(('학교', '유치원'))) \
            and not is_fake_school(nm, real_cores) else 0
        j = len(schools)
        schools.append([nm, city or m, m or city, 0, 0, [None] * len(names), kind])
        meta.append(None)                 # 학교 정보(설립구분·전화 등)는 다음 전체 수집 때 채운다
        coord.append(lookup_coord(nm, city or m))
        sidx[(core, typ, city or m)] = j
        by_ct.setdefault((core, typ), []).append(j)
        if city and city not in data['cities']:
            data['cities'].append(city)
            data['cities'].sort()
        if verbose:
            print('  + 새 학교:', nm, '/', city or m, flush=True)
        return j

    codes = data.get('codes')
    if not isinstance(codes, dict):
        codes = None                          # 기존 데이터(하위 호환) — 코드 없는 자료에는 생기지 않는다
    rows_added = lines_added = groups_added = 0
    for r in rows:
        nm = school_name(r['k'], r['contract'])
        if not nm:
            nm = r['k'] or '이름없음'
        city0 = city_of(r['m'])
        nm = canonical_name(nm, city0, data['cities'])
        own = own_dcode(r.get('k'), r.get('contract'), r.get('dcode'))
        i = None
        if own and codes is not None:
            ci = codes.get(own)
            if isinstance(ci, int) and 0 <= ci < len(schools):
                if _nz(schools[ci][0]) == _nz(nm):
                    i = ci                 # 같은 코드·같은 이름 → 바로 그 학교
                else:
                    # 같은 수요기관코드인데 이름이 달라졌다 → 교명 변경으로 자동 연결
                    i = find_school(nm, r['m'], r['date'])
                    if i != ci and link_renamed(data, ci, i):
                        if verbose:
                            print('  ↻ 수요기관코드 %s 교명 변경 자동 연결: %s → %s'
                                  % (own, schools[ci][0], schools[i][0]), flush=True)
        if i is None:
            i = find_school(nm, r['m'], r['date'])
        if own:
            if codes is None:
                codes = data.setdefault('codes', {})
            if codes.get(own) != i:
                codes[own] = i
        s = schools[i]
        c = CIDX[r['cat']]
        glist = s[5][c]
        if glist is None:
            glist = []
            s[5][c] = glist
        con_i = idx('conts', conts, r['contract'])
        it_i = idx('items', items, r['item'])
        co_i = idx('corps', corps, r['corp'])
        un_i = idx('units', units, r['unit'])
        su_i = idx('subs', subs, r['sub'])
        lk = (r['date'], con_i, it_i, co_i, r['qty'], un_i, r['uprc'], r['amt'])
        known = line_keys(i, c, glist)
        if lk in known:
            continue                       # 이미 있는 이력(겹쳐 조회한 구간)
        known.add(lk)
        gm = group_map(i, c, glist)
        g = gm.get((r['date'], con_i))
        line = [it_i, co_i, r['qty'], un_i, r['uprc'], r['amt'], su_i]
        if g is not None:
            g[2].append(line)
            g[2].sort(key=lambda x: -x[5])
        else:
            g = [r['date'], con_i, [line]]
            glist.insert(group_insert_pos(glist, r['date']), g)
            gm[(r['date'], con_i)] = g
            groups_added += 1
        lines_added += 1
        rows_added += 1
        t = touched.get(i)
        if t is None:
            touched[i] = [1, r['date']]
        else:
            t[0] += 1
            if r['date'] > t[1]:
                t[1] = r['date']

    for i, (n, last) in touched.items():
        s = schools[i]
        s[4] = (s[4] or 0) + n
        if last > s[3]:
            s[3] = last
    if len(coord) < len(schools):
        coord.extend([None] * (len(schools) - len(coord)))
    elif len(coord) > len(schools):
        del coord[len(schools):]
    if touched:
        data['rows_src'] = (data.get('rows_src') or 0) + rows_added
        data['lines_total'] = (data.get('lines_total') or 0) + lines_added
        data['groups_total'] = (data.get('groups_total') or 0) + groups_added
        data['date_max'] = max(data.get('date_max') or 0, max(schools[i][3] for i in touched))
    return {'rows_added': rows_added, 'lines_added': lines_added,
            'groups_added': groups_added, 'schools_touched': len(touched)}


# ---------------------------------------------------------------- 백업
def backup_files(backup_dir):
    """백업 폴더 안의 index_YYYYMMDD_HHMMSS.html 을 (시각, 이름, 경로) 로 돌려준다. 오래된 것부터."""
    out = []
    try:
        names = os.listdir(backup_dir)
    except OSError:
        return out
    for name in names:
        m = BACKUP_RE.match(name)
        if not m:
            continue                       # 규칙 밖 파일은 건드리지 않는다
        p = os.path.join(backup_dir, name)
        if os.path.isfile(p):
            out.append((m.group(1), name, p))
    out.sort()
    return out


def prune_backups(backup_dir, keep=BACKUP_KEEP, protect=None):
    """백업이 keep 개를 넘으면 이름(시각) 기준 가장 오래된 것부터 지워 keep 개만 남긴다."""
    files = backup_files(backup_dir)
    excess = len(files) - max(int(keep), 0)
    if excess <= 0:
        return []
    removed = []
    for _ts, name, fpath in files:
        if len(removed) >= excess:
            break
        if protect and os.path.abspath(fpath) == os.path.abspath(protect):
            continue                       # 방금 만든 백업은 먼저 지우지 않는다
        os.remove(fpath)
        removed.append(name)
    return removed


def backup_index(index_path, backup_dir=BACKUP_DIR, keep=BACKUP_KEEP, now=None):
    """덮어쓰기 직전의 index.html 을 백업 폴더에 index_YYYYMMDD_HHMMSS.html 로 복사한다.

    돌려주는 값: (복사한 경로, 지운 백업 이름 목록). index.html 이 없으면 (None, []).
    """
    if not os.path.isfile(index_path):
        return None, []
    os.makedirs(backup_dir, exist_ok=True)
    stamp = (now or dt.datetime.now(KST)).strftime('%Y%m%d_%H%M%S')
    dst = os.path.join(backup_dir, 'index_%s.html' % stamp)
    n = 1
    while os.path.exists(dst):             # 같은 초에 두 번 실행돼도 덮어쓰지 않는다
        dst = os.path.join(backup_dir, 'index_%s_%02d.html' % (stamp, n))
        n += 1
    shutil.copy2(index_path, dst)
    return dst, prune_backups(backup_dir, keep, protect=dst)


# ---------------------------------------------------------------- 재암호화
def write_page(html, data, enc, key, out_path):
    plain = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    packed = gzip.compress(plain, 9)
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, packed, None)
    new_enc = ("var ENC = {ver:'%s', iter:%d, salt:'%s', iv:'%s', ct:'%s'};"
               % (enc['ver'], enc['iter'], enc['salt'], b64e(iv), b64e(ct)))
    a, b = enc['span']
    out = html[:a] + new_enc + html[b:]
    tmp = out_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(out)
    os.replace(tmp, out_path)
    return len(plain), len(packed), len(out)


def verify_page(path, password, before, sample_new):
    """새 index.html 을 실제로 풀어 ①복호 ②기존 학교·이력 보존 ③신규 이력 반영을 확인한다."""
    html = open(path, encoding='utf-8').read()
    data, enc, _ = decrypt_page(html, password)
    problems = []
    if len(data['schools']) < len(before['schools']):
        problems.append('학교 수 감소 %d → %d' % (len(before['schools']), len(data['schools'])))
    if len(data.get('meta', [])) != len(data['schools']):
        problems.append('meta 길이 불일치')
    if 'coord' in data and len(data['coord']) != len(data['schools']):
        problems.append('coord 길이 불일치')
    old_schools = {s[0] + '|' + s[1]: s for s in before['schools']}
    lost = 0
    for s in data['schools']:
        o = old_schools.get(s[0] + '|' + s[1])
        if o is None:
            continue
        n_old = sum(len(g[2]) for c in o[5] if c for g in c)
        n_new = sum(len(g[2]) for c in s[5] if c for g in c)
        if n_new < n_old:
            lost += 1
    if lost:
        problems.append('이력이 줄어든 학교 %d곳' % lost)
    if (data.get('rows_src') or 0) < (before.get('rows_src') or 0):
        problems.append('원자료 건수 감소')
    # 신규 표본이 실제로 들어갔는지
    found = 0
    for nm, contract, date in sample_new:
        hit = False
        for s in data['schools']:
            if s[0] != nm:
                continue
            for c in s[5]:
                if not c or hit:
                    continue
                for g in c:
                    if g[0] == date and data['conts'][g[1]] == contract:
                        hit = True
                        break
        if hit:
            found += 1
    return problems, data, found


# ---------------------------------------------------------------- 점검
def audit_data(data, notes=None):
    """학교 정보(meta)·교명 연결(rename)이 지역과 어긋나는 곳을 찾는다(API 키 불필요).

    잡는 것(오류)
      - meta 길이·형식 오류, 나이스 시도코드와 학교의 시·도 불일치
      - 같은 학교알리미 코드(SHL_IDF_CD)·나이스 학교코드가 **다른 시·군·구** 항목에 중복으로 붙은 경우
        (이름이 같아도 시·도가 다르면 다른 학교다. 교명 변경으로 이어진 항목은 통과)
      - 교명 변경 연결(rename) 대상이 범위를 벗어나거나 자기 자신인 경우

    `notes` 를 주면 자동으로 옳고 그름을 가를 수 없어 사람이 한 번 봐야 하는 항목을 담아 준다.
    (같은 시·도 안에서 같은 이름·같은 코드가 두 항목 이상에 붙은 경우 — 발주처·행정구역 차이일 수도,
     동명이교 오매칭일 수도 있어 데이터만으로는 가를 수 없다)

    동명이교(예: 용인·금천 '동일중학교')에 다른 지역 학교 정보가 붙는 사고를 배포 전에 잡기 위한 점검이다.
    """
    problems = []
    schools = data.get('schools') or []
    meta = data.get('meta') or []
    if len(meta) != len(schools):
        problems.append('meta 길이 불일치 %d ≠ %d' % (len(meta), len(schools)))
    rename = data.get('rename') or {}
    for k, v in rename.items():
        try:
            a, b = int(k), int(v)
        except (TypeError, ValueError):
            problems.append('교명 변경 연결이 숫자가 아님 %r → %r' % (k, v))
            continue
        if not (0 <= a < len(schools) and 0 <= b < len(schools)) or a == b:
            problems.append('교명 변경 연결 대상 이상 %d → %d' % (a, b))
    codes = data.get('codes')
    if isinstance(codes, dict):
        for ck, ci in codes.items():
            if not isinstance(ci, int) or not (0 <= ci < len(schools)):
                problems.append('수요기관코드 연결 대상 이상 %r → %r' % (ck, ci))

    by_alimi, by_neis = {}, {}
    for i, s in enumerate(schools):
        m = meta[i] if i < len(meta) else None
        if not m:
            continue
        if len(m) != 8:
            problems.append('학교 정보 형식 오류 %s(%s)' % (s[0], s[1]))
            continue
        at, code = m[5], m[6]
        if code and not at:
            problems.append('나이스 시도 없이 학교코드만 있음 %s(%s)' % (s[0], s[1]))
        sido = sido_of(s[1])
        if at and sido in SIDO_ATPT and SIDO_ATPT[sido] != at:
            problems.append('나이스 시도 불일치 %s(%s): %s ≠ %s'
                            % (s[0], s[1], at, SIDO_ATPT[sido]))
        if m[4]:
            by_alimi.setdefault(m[4], []).append(i)
        if at and code:
            by_neis.setdefault((at, code), []).append(i)

    def _linked(a, b):
        return str(rename.get(str(a))) == str(b) or str(rename.get(str(b))) == str(a)

    for label, groups in (('학교알리미 코드', by_alimi), ('나이스 코드', by_neis)):
        for _key, idxs in groups.items():
            cities = {city_key(schools[i][1]) for i in idxs}
            if len(cities) < 2:
                continue
            pairs = [(a, b) for a in idxs for b in idxs if a < b]
            if pairs and all(_linked(a, b) for a, b in pairs):
                continue          # 교명 변경으로 이어진 항목(예: 계성여고 → 계성고)
            sidos = {sido_of(schools[i][1]) for i in idxs}
            if len(sidos) == 1 and len({_nz(schools[i][0]) for i in idxs}) == 1:
                # 같은 시·도 안 같은 이름 → 한 학교가 지역 표기만 달리 적힌 것(발주처·행정구역 차이)일 수도,
                # 다른 도시의 동명이교일 수도 있어 자동으로 판단하지 않고 확인 목록에만 남긴다.
                if notes is not None:
                    notes.append('%s 확인 필요(같은 이름·같은 코드, 지역만 다름): %s'
                                 % (label, ', '.join('%s(%s)' % (schools[i][0], schools[i][1])
                                                     for i in idxs)))
                continue
            detail = ', '.join('%s(%s)' % (schools[i][0], schools[i][1]) for i in idxs)
            problems.append('%s가 다른 지역 항목에 중복: %s' % (label, detail))
    return problems


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--index', default='index.html')
    ap.add_argument('--days', type=int, default=14, help='기존 기준일에서 겹쳐 다시 조회할 일수')
    ap.add_argument('--max-calls', type=int, default=400)
    ap.add_argument('--dry-run', action='store_true', help='수집·병합만 하고 파일은 쓰지 않는다')
    ap.add_argument('--report', default='', help='결과 요약 JSON 경로(선택)')
    ap.add_argument('--backup-dir', default='',
                    help='직전 index.html 백업 폴더 (기본: index.html 옆 .backup/)')
    ap.add_argument('--keep-backups', type=int, default=BACKUP_KEEP,
                    help='백업 최대 보관 개수 (기본 10)')
    ap.add_argument('--no-backup', action='store_true', help='백업하지 않는다(시험용)')
    ap.add_argument('--audit', action='store_true',
                    help='학교 정보·교명 연결의 지역 불일치만 점검하고 끝낸다 (DATA_GO_KR_KEY 불필요)')
    a = ap.parse_args()

    password = os.environ.get('SITE_PASSWORD') or ''
    api_key = os.environ.get('DATA_GO_KR_KEY') or ''
    if not password or (not api_key and not a.audit):
        print('SITE_PASSWORD(와 --audit 이 아니면 DATA_GO_KR_KEY) 환경변수가 필요합니다.', file=sys.stderr)
        return 2

    html = open(a.index, encoding='utf-8').read()
    before, enc, key = decrypt_page(html, password)
    if a.audit:
        notes = []
        problems = audit_data(before, notes)
        print('점검: 학교·기관 %d곳 · 학교 정보 %d곳 · 좌표 %d곳 · 지역 불일치 %d건 · 확인 필요 %d건'
              % (len(before['schools']),
                 sum(1 for m in (before.get('meta') or []) if m),
                 sum(1 for c in (before.get('coord') or []) if c), len(problems), len(notes)), flush=True)
        for p in problems:
            print('  - ' + p, flush=True)
        for n in notes:
            print('  ? ' + n, flush=True)
        return 0 if not problems else 6
    meta_problems_before = set(audit_data(before))
    old_digest = (len(before['schools']), before.get('rows_src'), before.get('date_max'))
    print('기존: 학교·기관 %d곳 · 원자료 %s건 · 기준일 %s' % old_digest, flush=True)

    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    end = today.strftime('%Y%m%d')
    last = str(before.get('date_max') or today.strftime('%Y%m%d'))
    try:
        start_d = dt.datetime.strptime(last, '%Y%m%d').date() - dt.timedelta(days=a.days)
    except ValueError:
        start_d = today - dt.timedelta(days=a.days)
    if (today - start_d).days > MAX_RANGE_DAYS:
        print('경고: 마지막 기준일(%s)이 오래되어 조회 구간을 %d일로 줄입니다. '
              '그 이전 구간은 전체 재수집이 필요합니다.' % (last, MAX_RANGE_DAYS), flush=True)
        start_d = today - dt.timedelta(days=MAX_RANGE_DAYS)
    start = start_d.strftime('%Y%m%d')

    print('조회 구간: %s ~ %s (%d일) · 시도 %d × 품목 %d'
          % (start, end, (today - start_d).days, len(REGIONS), len(CODES)), flush=True)
    try:
        items, calls = fetch_window(api_key, start, end, a.max_calls)
    except Exception as e:  # noqa: BLE001
        print('수집 실패: %s' % e, file=sys.stderr)
        return 3
    rows, dropped = rows_from_items(items)
    print('수집: API 호출 %d회 · 받은 항목 %d건 → 병합 대상 %d건 (제외 %d건)'
          % (calls, len(items), len(rows), dropped), flush=True)
    if not rows:
        print('새로 받은 계약이 없습니다. index.html 을 그대로 둡니다.', flush=True)
        _summary(a, {'rows_added': 0, 'lines_added': 0, 'groups_added': 0,
                     'schools_touched': 0, 'api_calls': calls, 'changed': False})
        return 0

    stats = merge(before, rows)
    print('병합: 새 계약 %d건 · 새 이력 %d줄 · 새 묶음 %d개 · 손댄 학교·기관 %d곳'
          % (stats['rows_added'], stats['lines_added'], stats['groups_added'],
             stats['schools_touched']), flush=True)
    if stats['rows_added'] == 0:
        print('이미 모두 들어 있는 계약뿐입니다. index.html 을 그대로 둡니다.', flush=True)
        _summary(a, dict(stats, api_calls=calls, changed=False))
        return 0

    # 이번 병합이 학교 정보·교명 연결의 지역 불일치를 새로 만들었으면 파일을 쓰지 않고 멈춘다.
    new_problems = [p for p in audit_data(before) if p not in meta_problems_before]
    if new_problems:
        print('점검 실패: 이번 병합으로 지역 불일치가 생겼습니다. index.html 을 쓰지 않습니다.',
              file=sys.stderr)
        for p in new_problems:
            print('  - ' + p, file=sys.stderr)
        return 4

    if a.dry_run:
        print('[dry-run] 파일을 쓰지 않았습니다. (백업도 만들지 않음)', flush=True)
        _summary(a, dict(stats, api_calls=calls, changed=False, dry_run=True))
        return 0

    sample = []
    seen_s = set()
    for r in rows[:400]:
        nm = school_name(r['k'], r['contract']) or r['k']
        if (nm, r['contract'], r['date']) in seen_s:
            continue
        seen_s.add((nm, r['contract'], r['date']))
        sample.append((nm, r['contract'], r['date']))
        if len(sample) >= 12:
            break

    # 덮어쓰기 직전 파일을 백업한다. 여기서 실패하면 index.html 을 건드리지 않고 멈춘다.
    backup_dir = a.backup_dir or os.path.join(os.path.dirname(os.path.abspath(a.index)),
                                              BACKUP_DIR)
    bak, removed = None, []
    if not a.no_backup:
        try:
            bak, removed = backup_index(a.index, backup_dir, a.keep_backups)
        except OSError as e:
            print('백업 실패: %s\nindex.html 을 덮어쓰지 않고 멈춥니다.' % e, file=sys.stderr)
            return 5
        print('백업: %s (보관 %d개)%s'
              % (bak, len(backup_files(backup_dir)),
                 ' · 오래된 백업 삭제: ' + ', '.join(os.path.basename(x) for x in removed)
                 if removed else ''), flush=True)

    json_len, gz_len, page_len = write_page(html, before, enc, key, a.index)
    problems, data, found = verify_page(a.index, password, before, sample)
    print('재암호화: 평문 %.1fKB → gzip %.1fKB · index.html %.1fKB'
          % (json_len / 1024, gz_len / 1024, page_len / 1024), flush=True)
    print('검증: 복호 OK · 학교·기관 %d곳 · 원자료 %s건 · 기준일 %s · 신규 표본 반영 %d/%d'
          % (len(data['schools']), data.get('rows_src'), data.get('date_max'), found, len(sample)),
          flush=True)
    if problems:
        for p in problems:
            print('검증 문제:', p, file=sys.stderr)
        return 4
    _summary(a, dict(stats, api_calls=calls, changed=True, schools_total=len(data['schools']),
                     rows_src=data.get('rows_src'), date_max=data.get('date_max'),
                     page_kb=round(page_len / 1024, 1), verify_sample=found,
                     backup=os.path.basename(bak) if bak else None,
                     backups_removed=[os.path.basename(x) for x in removed],
                     backups_kept=len(backup_files(backup_dir))))
    return 0


def _summary(a, obj):
    obj = dict(obj, at=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='seconds'))
    if a.report:
        with open(a.report, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write('### 주방기구 기초자료 자동 최신화\n\n')
            for k, v in obj.items():
                f.write('- %s: `%s`\n' % (k, v))
    print(json.dumps(obj, ensure_ascii=False))


if __name__ == '__main__':
    sys.exit(main())
