#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""수요기관코드(dminsttCd) 교명 추적 시험.

    python3 scripts/test_dcode.py

확인하는 것
  - 학교가 직접 발주한 계약(수요기관명 = 계약명 학교)일 때만 코드를 인정한다.
  - 교육청·교육지원청 발주, 계약명에 다른 학교가 있는 경우에는 코드를 쓰지 않는다.
  - 코드가 이미 있는 학교의 이름이 바뀌면 옛 항목 → 새 항목으로 교명 변경을 자동 연결한다.
  - 코드가 없는 기존 데이터·기존 코드 경로는 그대로 동작한다(하위 호환).
"""
import copy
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


def empty_data(schools, meta, coords=None):
    d = {'v': 2, 'cats': [n for _k, n in U.CATS], 'cities': [],
         'subs': [], 'items': [], 'conts': [], 'corps': [], 'units': [],
         'schools': copy.deepcopy(schools), 'meta': copy.deepcopy(meta),
         'lines_total': 0, 'groups_total': 0, 'rows_src': 0,
         'date_min': 0, 'date_max': 0, 'files': 0, 'rename': {}, 'closed': {},
         'coord': [list(c) if c else None for c in (coords or [None] * len(schools))]}
    return d


def school(name, city):
    return [name, city, city, 0, 0, [None] * len(U.CATS), 1]


def meta_j():
    return [0, 20100301, '0212345678', '0212345679', 'x', 'B10', '7010001', '']


def row(k, contract, city, dcode='', date=20261101, cat='oven'):
    return {'date': date, 'cat': cat, 'sub': '상업용오븐', 'item': '테스트 오븐',
            'k': k, 'contract': contract, 'corp': '테스트상사', 'unit': '대',
            'qty': 1, 'uprc': 1000000, 'amt': 1000000, 'm': city, 'dcode': dcode}


def main():
    print('[1] own_dcode — 학교 본인 발주일 때만 인정')
    check(U.own_dcode('테스트고등학교', '테스트고등학교 급식기구 구입', 'D100') == 'D100',
          '학교 본인 발주 → 코드 인정')
    check(U.own_dcode('테스트고', '테스트고 급식기구 구입', 'D100') == 'D100',
          '약칭 발주도 수요기관명 = 계약명 학교 → 코드 인정')
    check(U.own_dcode('서울특별시강북교육지원청', '테스트고등학교 급식실 기구 구입', 'D100') == '',
          '교육지원청 발주 → 코드 버림')
    check(U.own_dcode('서울특별시교육청', '테스트고등학교 식생활관 개선', 'D100') == '',
          '교육청 발주 → 코드 버림')
    check(U.own_dcode('영등포중학교', '당서초등학교 급식기구 구입', 'D100') == '',
          '계약명에 다른 학교 → 코드 버림')
    check(U.own_dcode('테스트고등학교', '테스트고등학교 급식기구 구입', '') == '',
          '코드 없으면 빈 값')
    check(U.own_dcode('정명고등학교', '2026학년도 신설교 정명고등학교 급식기구', 'D200') == 'D200',
          '신설학교 본인 발주 → 코드 인정')

    print('[2] rows_from_items — dminsttCd를 dcode로 저장')
    items = [{'dmndInsttDivNm': '교육기관', 'prdctClsfcNo': '48101517', 'cntrctDlvrReqDate': '20261101',
              'cntrctDlvrReqNo': '1', 'cntrctDlvrReqChgOrd': '00', 'prdctSno': '1',
              'dminsttCd': 'D100', 'dminsttNm': '테스트고등학교', 'cntrctDlvrReqNm': '테스트고등학교 급식기구 구입',
              'dtilPrdctClsfcNoNm': '상업용오븐', 'prdctIdntNoNm': '상업용오븐, 테스트 오븐',
              'corpNm': '테스트상사', 'prdctUnit': '대', 'prdctQty': 1, 'prdctUprc': 1000000,
              'prdctAmt': 1000000, 'dminsttRgnNm': '서울특별시 강북구'}]
    rows, dropped = U.rows_from_items(items)
    check(dropped == 0 and len(rows) == 1, '행 1개 생성')
    check(rows[0].get('dcode') == 'D100', "행에 dcode='D100' 저장")
    check(rows[0].get('k') == '테스트고등학교', '수요기관명은 그대로')

    print('[3] 하위 호환 — 코드 없는 자료에는 codes 키가 생기지 않는다')
    d = empty_data([school('산마루초등학교', '경기도 남양주시')], [meta_j()])
    U.merge(d, [row('산마루초', '산마루초 급식기구 구입', '경기도 남양주시')], verbose=False)
    check('codes' not in d, 'dcode 빈 자료 → codes 키 없음')
    check(d['rename'] == {}, 'rename 변화 없음')

    print('[4] 코드 처음 보면 기록만 하고 기존 학교에 그대로 붙인다')
    d = empty_data([school('테스트고등학교', '서울특별시 강북구')], [meta_j()])
    st = U.merge(d, [row('테스트고등학교', '테스트고등학교 급식기구 구입', '서울특별시 강북구', 'D100')], verbose=False)
    check(len(d['schools']) == 1, '새 학교 안 생김')
    check(st['rows_added'] == 1, '이력 1줄 추가')
    check(d.get('codes') == {'D100': 0}, 'codes[D100] = 0 기록')
    check(d['rename'] == {}, 'rename 변화 없음')

    print('[5] 이름이 바뀌면(같은 코드) 교명 변경 자동 연결 — 새 이름 항목이 따로 있을 때')
    d = empty_data([school('테스트고등학교', '서울특별시 강북구'),
                    school('예시고등학교', '서울특별시 강북구')],
                   [meta_j(), meta_j()], [[37.62, 127.01], [37.63, 127.02]])
    d['codes'] = {'D100': 0}
    d['rename'] = {'9': 0} if False else {}
    # 옛 이름을 가리키던 기존 연결도 새 이름으로 따라가야 한다.
    d['schools'].append(school('가나다고등학교', '서울특별시 강북구'))
    d['meta'].append(None)
    d['coord'].append(None)
    d['rename']['2'] = 0
    st = U.merge(d, [row('예시고등학교', '예시고등학교 급식기구 구입', '서울특별시 강북구', 'D100')], verbose=False)
    check(len(d['schools']) == 3, '항목 수 그대로')
    check(d['rename'].get('0') == 1, 'rename[0] → 1 (테스트고 → 솔샘고)')
    check(d['rename'].get('2') == 1, '기존 rename[2]도 1로 갱신')
    check(d['codes'] == {'D100': 1}, 'codes[D100] → 1')
    check(d['schools'][1][4] == 1 and d['schools'][0][4] == 0, '새 이력은 솔샘고에 붙음')
    check(d['coord'][0] == [37.63, 127.02], '옛 항목 좌표도 현재 학교 좌표로')
    check(U.audit_data(d) == [], 'audit 통과')

    print('[6] 이름이 바뀌었는데 새 이름 항목이 없으면 새 항목을 만들고 연결')
    d = empty_data([school('테스트고등학교', '서울특별시 강북구')], [meta_j()], [[37.62, 127.01]])
    d['codes'] = {'D100': 0}
    st = U.merge(d, [row('예시고등학교', '예시고등학교 급식기구 구입', '서울특별시 강북구', 'D100')], verbose=False)
    check(len(d['schools']) == 2 and d['schools'][1][0] == '예시고등학교', '새 이름 항목 생성')
    check(d['rename'].get('0') == 1, 'rename[0] → 1')
    check(d['codes'] == {'D100': 1}, 'codes[D100] → 1')
    check(d['schools'][1][4] == 1, '새 이력은 새 항목에 붙음')
    check(d['meta'][1] is None and len(d['meta']) == 2, 'meta 길이 유지')
    check(U.audit_data(d) == [], 'audit 통과')

    print('[7] 이름이 같으면 코드가 같아도 다른 항목을 만들지 않는다')
    d = empty_data([school('테스트고등학교', '서울특별시 강북구')], [meta_j()])
    d['codes'] = {'D100': 0}
    U.merge(d, [row('테스트고등학교', '테스트고등학교 급식기구 구입', '서울특별시 강북구', 'D100')], verbose=False)
    check(len(d['schools']) == 1 and d['rename'] == {} and d['codes'] == {'D100': 0},
          '그대로 0번 학교에 추가')

    print('[8] audit — codes 대상이 이상하면 잡는다')
    d = empty_data([school('테스트고등학교', '서울특별시 강북구')], [meta_j()])
    d['codes'] = {'D100': 99}
    check(any('수요기관코드' in p for p in U.audit_data(d)), '범위 밖 코드 대상 → 잡음')

    print()
    if FAIL:
        print('실패 %d건' % len(FAIL))
        return 1
    print('모두 통과')
    return 0


if __name__ == '__main__':
    sys.exit(main())
