#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""약칭·발주기관 지역 차이 병합 규칙 시험.

    python3 scripts/test_alias.py

index.html 없이(API 없이) 병합 규칙만 확인한다.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import update_data as U   # noqa: E402

FAIL = []


def check(cond, msg):
    print(('  OK  ' if cond else '  FAIL') + ' ' + msg)
    if not cond:
        FAIL.append(msg)


def empty_data(schools, meta):
    return {'v': 2, 'cats': [n for _k, n in U.CATS], 'cities': [],
            'subs': [], 'items': [], 'conts': [], 'corps': [], 'units': [],
            'schools': copy.deepcopy(schools), 'meta': copy.deepcopy(meta),
            'lines_total': 0, 'groups_total': 0, 'rows_src': 0,
            'date_min': 0, 'date_max': 0, 'files': 0, 'rename': {}, 'closed': {}}


def row(name, city, date=20261101, cat='oven'):
    return {'date': date, 'cat': cat, 'sub': '상업용오븐', 'item': '테스트 오븐',
            'k': name, 'contract': '테스트 ' + name + ' 급식기구 구입',
            'corp': '테스트상사', 'unit': '대', 'qty': 1, 'uprc': 1000000, 'amt': 1000000,
            'm': city}


def main():
    print('[1] 약칭 확장')
    check(U.expand_abbr('산마루초') == '산마루초등학교', '산마루초 → 산마루초등학교')
    check(U.expand_abbr('동여중') == '동여자중학교', '동여중 → 동여자중학교')
    check(U.expand_abbr('중대부고') == '중앙대학교사범대학부속고등학교', '중대부고 → 중앙대학교사범대학부속고등학교')
    check(U.expand_abbr('신설광교초') == '광교초등학교', '신설광교초 → 광교초등학교')
    check(U.expand_abbr('가평고등학교') == '가평고등학교', '정식명은 그대로')

    print('[2] 별칭표')
    check(len(U.ALIAS_CITY) > 50, '지역별 별칭 %d개' % len(U.ALIAS_CITY))
    check(U.canonical_name('산마루초', '경기도 남양주시') == '산마루초등학교',
          '산마루초(남양주) → 산마루초등학교')

    print('[3] 발주기관 소재지가 다른 시·군·구로 적힌 계약 → 기존 학교로 병합')
    schools = [['산마루초등학교', '경기도 구리시', '경기도 구리시', 20260101, 3,
                [[[20260101, 0, [[0, 0, 1, 0, 1000000, 1000000, 0]]]], None, None, None, None,
                 None, None, None, None, None, None], 1]]
    meta = [[0, 20160601, '0315702896', '0315702800', 'x', 'J10', '7652288', '']]
    data = empty_data(schools, meta)
    data['conts'] = ['테스트 기존 계약']
    data['items'] = ['테스트 오븐']
    data['corps'] = ['테스트상사']
    data['units'] = ['대']
    data['subs'] = ['상업용오븐']
    stats = U.merge(data, [row('산마루초', '경기도 남양주시')], verbose=False)
    check(len(data['schools']) == 1, '학교 수 그대로 1곳')
    check(data['schools'][0][0] == '산마루초등학교', '이름 그대로')
    check(stats['rows_added'] == 1, '이력 1줄 추가')
    check(len(data['meta']) == 1, 'meta 길이 유지')

    print('[4] 정말 새 학교면 정식 교명으로 만든다')
    stats = U.merge(data, [row('새솔초', '경기도 이천시')], verbose=False)
    check(len(data['schools']) == 2, '새 학교 1곳 추가')
    check(data['schools'][1][0] == '새솔초등학교', '새 학교 이름이 새솔초등학교')
    check(len(data['meta']) == len(data['schools']), 'meta 길이 일치')

    print('[5] 동명이교 ― 지역이 다르면 같은 이름 학교로 합치지 않는다')
    # 용인·금천 '동일중학교'처럼 시·도가 다른 동명이교는 각자 항목으로 둔다.
    schools2 = [['동일중학교', '경기도 용인시', '경기도 용인시 수지구', 20260101, 1,
                 [None, [[20260101, 0, [[0, 0, 1, 0, 1000000, 1000000, 0]]]], None, None, None,
                  None, None, None, None, None, None], 1],
                ['동일중학교', '서울특별시 금천구', '서울특별시 금천구', 20260101, 1,
                 [None, [[20260101, 0, [[0, 0, 1, 0, 1000000, 1000000, 0]]]], None, None, None,
                  None, None, None, None, None, None], 1]]
    data2 = empty_data(schools2, [None, None])
    data2['conts'] = ['테스트 기존 계약']
    data2['items'] = ['테스트 오븐']
    data2['corps'] = ['테스트상사']
    data2['units'] = ['대']
    data2['subs'] = ['상업용오븐']
    data2['cities'] = ['경기도 용인시', '서울특별시 금천구']
    U.merge(data2, [row('동일중학교', '경기도 용인시 수지구', date=20261201)], verbose=False)
    check(len(data2['schools']) == 2, '용인 계약이 금천 항목을 만들거나 늘리지 않음')
    check(sum(len(g[2]) for c in data2['schools'][0][5] if c for g in c) == 2, '용인 항목에만 이력 추가')
    check(sum(len(g[2]) for c in data2['schools'][1][5] if c for g in c) == 1, '금천 항목 이력 그대로')

    print('[6] 이름 앞에 다른 시·군·구가 붙은 학교로는 합치지 않는다')
    # 김포나진초등학교가 경기에서 유일해도, 부천 발주 '나진초' 계약을 김포 학교로 붙이면 안 된다.
    schools3 = [['김포나진초등학교', '경기도 김포시', '경기도 김포시', 20260101, 1, [None] * 11, 1]]
    data3 = empty_data(schools3, [None])
    data3['conts'] = ['테스트 기존 계약']
    data3['items'] = ['테스트 오븐']
    data3['corps'] = ['테스트상사']
    data3['units'] = ['대']
    data3['subs'] = ['상업용오븐']
    data3['cities'] = ['경기도 김포시', '경기도 부천시']
    U.merge(data3, [row('나진초', '경기도 부천시', date=20261201)], verbose=False)
    check(len(data3['schools']) == 2, '합치지 않고 새 항목으로 둔다')
    check(data3['schools'][1][0] == '나진초등학교', '새 항목 이름은 나진초등학교')
    check(data3['schools'][0][1] == '경기도 김포시', '김포나진초 항목은 그대로')

    print('[6-2] 이름 앞에 자기 지역이 붙은 학교는 그 지역이 아닌 발주처 계약도 같은 학교로')
    # 양주도담학교(양주시)는 이름에 자기 지역 '양주'가 붙어 있다. 의정부 발주 계약도 같은 학교다.
    # 2026-12-02 21묶음 병합 뒤 이 규칙이 없으면 의정부 발주 때마다 항목이 다시 갈라진다.
    schools5 = [['양주도담학교', '경기도 양주시', '경기도 양주시', 20260101, 1, [None] * 11, 0]]
    data5 = empty_data(schools5, [None])
    data5['conts'] = ['테스트 기존 계약']
    data5['items'] = ['테스트 오븐']
    data5['corps'] = ['테스트상사']
    data5['units'] = ['대']
    data5['subs'] = ['상업용오븐']
    data5['cities'] = ['경기도 양주시', '경기도 의정부시']
    U.merge(data5, [row('양주도담학교', '경기도 의정부시', date=20261201)], verbose=False)
    check(len(data5['schools']) == 1, '의정부 발주 계약이 새 항목을 만들지 않는다')
    check(sum(len(g[2]) for c in data5['schools'][0][5] if c for g in c) == 1, '양주 항목에 이력 추가')

    print('[7] 지역 불일치 점검(audit)')
    # 다른 시·도 학교 정보(나이스 코드)가 붙으면 잡는다.
    bad = empty_data([['동일중학교', '경기도 용인시', '경기도 용인시', 20260101, 1, [None] * 11, 1]],
                     [[0, 19681216, '028039805', '028020991',
                       'f9b59d15-55c3-4318-9f62-e4af23c4bce5', 'B10', '7041176', '']])
    probs = U.audit_data(bad)
    check(any('시도 불일치' in p for p in probs), '경기 학교에 서울 나이스 코드 → 잡음')
    # 같은 코드가 다른 지역 항목에 중복으로 붙으면 잡는다.
    dup = empty_data([['동일중학교', '경기도 용인시', '경기도 용인시', 20260101, 1, [None] * 11, 1],
                      ['동일중학교', '서울특별시 금천구', '서울특별시 금천구', 20260101, 1, [None] * 11, 1]],
                     [['0', 19681216, '028039805', '028020991',
                       'f9b59d15-55c3-4318-9f62-e4af23c4bce5', 'B10', '7041176', ''],
                      [0, 19681216, '028039805', '028020991',
                       'f9b59d15-55c3-4318-9f62-e4af23c4bce5', 'B10', '7041176', '']])
    probs = U.audit_data(dup)
    check(any('중복' in p for p in probs), '같은 코드가 지역 다른 두 항목에 → 잡음')
    # 같은 이름이면 지역 표기만 다른 한 학교이므로 통과.
    same = empty_data([['자운학교', '경기도 고양시', '경기도 고양시 일산동구', 20260101, 1, [None] * 11, 1],
                       ['자운학교', '경기도 파주시', '경기도 파주시', 20260101, 1, [None] * 11, 1]],
                      [[0, 20080301, '', '', 'x', 'J10', '7530987', ''],
                       [0, 20080301, '', '', 'x', 'J10', '7530987', '']])
    check(U.audit_data(same) == [], '같은 이름·같은 코드 → 통과')
    # 교명 변경으로 이어진 두 항목도 통과.
    ren = empty_data([['계성고등학교', '서울특별시 성북구', '서울특별시 성북구', 20260101, 1, [None] * 11, 1],
                      ['계성여자고등학교', '서울특별시 중구', '서울특별시 중구', 20260101, 1, [None] * 11, 1]],
                     [[1, 19440908, '', '', 'y', 'B10', '7011312', ''],
                      [1, 19440908, '', '', 'y', 'B10', '7011312', '']])
    ren['rename'] = {'1': 0}
    check(U.audit_data(ren) == [], '교명 변경 연결이면 통과')

    print()
    if FAIL:
        print('실패 %d건' % len(FAIL))
        return 1
    print('모두 통과')
    return 0


if __name__ == '__main__':
    sys.exit(main())
