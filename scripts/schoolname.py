# -*- coding: utf-8 -*-
"""계약명·수요기관에서 학교명 뽑는 규칙 (work/schoolname.py 와 같은 규칙).

- 계약(납품요구)명에서 학교 이름 후보를 찾고, 그 핵심이 수요기관 핵심과 맞으면
  수요기관 정식명을, 아니면 계약명에 적힌 학교명을 쓴다.
- 원본(work/schoolname.py)과 동일하게 유지해야 기존 데이터와 학교가 갈라지지 않는다.
"""
import re

SUF = [('고등학교병설유치원', '유'), ('중학교병설유치원', '유'), ('초등학교병설유치원', '유'),
       ('고등학교', '고'), ('중학교', '중'), ('초등학교', '초'), ('병설유치원', '유'), ('유치원', '유'),
       ('고교', '고'), ('분교장', '분'), ('분교', '분'), ('학교', ''), ('고', '고'), ('중', '중'), ('초', '초')]
OFFICE = re.compile(r'(교육지원청|교육청|교육과학기술|교육감|교육부|교육원|교육연수원|직속기관|본청)')
GENERIC = {'병설유치원', '유치원', '분교', '분교장', '학교', '본교', '신설학교', '사립학교', '공립학교'}
PUNCT = '()[]{}〈〉「」『』〔〕,·/−_'
TAIL = ('학교', '유치원', '병설유치원', '분교장', '분교', '고교', '초', '중', '고')
# 품명이 학교명처럼 보이는 경우(냉장고·소독고·보관고 …) 차단
PROD_END = ('장고', '독고', '관고', '건고', '온고', '력고', '수고', '합고', '동고', '냉고')
PROD_WORD = ('기구', '구매', '설치', '보관', '살균', '건조', '세척', '조리', '급식', '공고', '견적', '납품', '제작')
# 학교가 아닌 기구·서류 이름(그대로 수요기관에 적혀 오는 경우가 있다 — 예: 보냉고)
FAKE_EXACT = {'보냉고', '보온보냉고', '냉장고', '온장고', '소독고', '건조고', '살균고', '보관고', '저장고',
              '진열고', '해동고', '숙성고', '취반고', '보온고', '문서고', '체육창고', '창고', '작업대',
              '특성화고', '직업계고', '사립고', '신설학고', '혁신지원국고'}
# '~고'가 붙은 기구 이름 꽁리 (실제 학교 약칭과 겹치면 학교로 본다)
PROD_SUF = ('냉고', '온고', '장고', '독고', '관고', '건고', '균고', '반고', '창고')


def is_fake_school(name, real_cores=None):
    """학교명이 아니라 기구명이 학교처럼 들어온 것인지 판단한다.

    - FAKE_EXACT 에 있으면 가짜
    - '~고' 약칭인데 기구 꿁미로 끝나고, 실제 학교 이름(real_cores) 어디에도
      해당 핵심이름이 없으면 가짜 (예: 보냉고 → '보냉' 학교 없음)
    """
    n = str(name or '').strip()
    if not n:
        return False
    if n in FAKE_EXACT:
        return True
    if n.endswith(('학교', '유치원')):
        return False
    core, typ, _ = split_name(n)
    if typ not in ('고', '중', '초'):
        return False
    if not n.endswith(PROD_SUF):
        return False
    if real_cores:
        for c in real_cores:
            if not c:
                continue
            if c == core or c.endswith(core) or core.endswith(c):
                return False
    return True


def clean_name(raw):
    s = str(raw or '').strip()
    if not s:
        return ''
    toks = s.split()
    keep = [t for t in toks if not OFFICE.search(t)]
    if not keep:
        keep = [toks[-1]]
    n = ' '.join(keep).strip()
    n = re.sub(r'^[0-9]+(?=[가-힣])', '', n)
    return n


def split_name(n):
    for suf, typ in SUF:
        if len(n) > len(suf) and n.endswith(suf):
            return n[:-len(suf)], typ, suf
    return n, '', ''


def _find_school(contract):
    s = str(contract or '')
    for ch in PUNCT:
        s = s.replace(ch, ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    # 앞의 학년도 표기 등 제거
    s = re.sub(r'^[0-9]{4}\s*학년도\s*', '', s)
    toks = s.split()
    for t in toks:
        t2 = re.sub(r'^[0-9]+(?=[가-힣])', '', t)
        if len(t2) < 3:
            continue
        if t2 in GENERIC:
            continue
        if t2.endswith(PROD_END):
            continue
        if any(w in t2 for w in PROD_WORD):
            continue
        if t2.endswith(TAIL):
            return t2
    return ''


def school_name(dminstt, contract):
    k = clean_name(dminstt) or str(dminstt or '').strip() or '이름없음'
    cs = _find_school(contract)
    if not cs:
        return k
    cs_clean = clean_name(cs)
    if not cs_clean or cs_clean in GENERIC:
        return k
    ccore = split_name(cs_clean)[0]
    kcore = split_name(k)[0]
    match = False
    if ccore and kcore:
        if ccore == kcore:
            match = True
        elif len(ccore) >= 2 and len(kcore) >= 2 and (ccore in kcore or kcore in ccore):
            match = True
        if cs_clean in k:
            match = True
    if match:
        return k
    return cs_clean
