#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""직전 index.html 백업·10개 순환(log rotation) 동작 점검.

  python3 scripts/test_backup.py                      # 모의 폴더로 도는 빠른 점검
  SITE_PASSWORD=... python3 scripts/test_backup.py --full   # 실제 index.html 로 처음부터 끝까지(API 는 모의)

--full 은 저장소의 index.html 을 임시 폴더로 복사해, 조달 API 응답만 가짜로 바꾼 채
update_data.main() 을 그대로 돌린다. 확인하는 것:
  · 덮어쓰기 직전 index.html 이 .backup/index_*.html 로 남고, 그 내용이 실행 전과 같은가
  · 새 index.html 이 바뀌었고(암호문 교체) 다시 풀리는가
  · 신규 계약이 0건인 실행(2회차)에서는 백업을 새로 만들지 않는가
"""
import datetime as dt
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_data as u  # noqa: E402

BASE = dt.datetime(2026, 1, 1, 5, 0, 0, tzinfo=u.KST)
FAILS = []


def check(cond, label):
    print(('  OK   ' if cond else '  FAIL ') + label)
    if not cond:
        FAILS.append(label)


# ---------------------------------------------------------------- 모의 순환
def test_rotation():
    print('[1] 모의 폴더 — 11개째에서 가장 오래된 1개 삭제 · 10개 유지')
    with tempfile.TemporaryDirectory() as d:
        idx = os.path.join(d, 'index.html')
        bdir = os.path.join(d, '.backup')
        with open(idx, 'w', encoding='utf-8') as f:
            f.write('처음')
        names = []
        for i in range(10):
            with open(idx, 'w', encoding='utf-8') as f:
                f.write('버전%d' % i)
            path, removed = u.backup_index(idx, bdir, 10, now=BASE + dt.timedelta(days=i))
            names.append(os.path.basename(path))
            check(removed == [], '  %d개째 백업: 삭제 없음 (%s)' % (i + 1, names[-1]))
            check(open(path, encoding='utf-8').read() == '버전%d' % i,
                  '  백업 내용 = 덮어쓰기 직전 내용')
        check(len(u.backup_files(bdir)) == 10, '10개에서 멈춤')

        # 11개째
        with open(idx, 'w', encoding='utf-8') as f:
            f.write('버전10')
        path, removed = u.backup_index(idx, bdir, 10, now=BASE + dt.timedelta(days=10))
        left = [n for _ts, n, _p in u.backup_files(bdir)]
        check(removed == [names[0]], '11개째: 가장 오래된 %s 삭제' % names[0])
        check(len(left) == 10, '다시 10개')
        check(names[0] not in left, '삭제된 파일이 폴더에 없음')
        check(os.path.basename(path) in left, '방금 만든 백업은 남음')
        check(left[0] == names[1], '남은 것 중 가장 오래된 것은 2번째(%s)' % names[1])

        # 12개째도 계속 10개
        for i in range(11, 14):
            with open(idx, 'w', encoding='utf-8') as f:
                f.write('버전%d' % i)
            u.backup_index(idx, bdir, 10, now=BASE + dt.timedelta(days=i))
        check(len(u.backup_files(bdir)) == 10, '여러 번 더 돌려도 항상 10개')


def test_same_second_and_foreign():
    print('[2] 같은 초에 두 번 · 규칙 밖 파일 보존')
    with tempfile.TemporaryDirectory() as d:
        idx = os.path.join(d, 'index.html')
        bdir = os.path.join(d, '.backup')
        with open(idx, 'w', encoding='utf-8') as f:
            f.write('A')
        p1, _ = u.backup_index(idx, bdir, 10, now=BASE)
        p2, _ = u.backup_index(idx, bdir, 10, now=BASE)
        check(p1 != p2, '같은 시각이어도 덮어쓰지 않고 다른 이름(%s, %s)'
              % (os.path.basename(p1), os.path.basename(p2)))
        keep = os.path.join(bdir, '메모.txt')
        with open(keep, 'w', encoding='utf-8') as f:
            f.write('건드리지 말 것')
        for i in range(1, 12):
            with open(idx, 'w', encoding='utf-8') as f:
                f.write('B%d' % i)
            u.backup_index(idx, bdir, 10, now=BASE + dt.timedelta(hours=i))
        check(os.path.exists(keep), '규칙 밖 파일은 지우지 않음')
        check(len(u.backup_files(bdir)) == 10, '백업은 10개 유지(규칙 밖 파일 제외)')


def test_missing_index():
    print('[3] index.html 이 없을 때')
    with tempfile.TemporaryDirectory() as d:
        path, removed = u.backup_index(os.path.join(d, '없음.html'), os.path.join(d, '.backup'))
        check(path is None and removed == [], '백업하지 않고 (None, []) 반환')


# ---------------------------------------------------------------- 실제 파일
def test_full():
    password = os.environ.get('SITE_PASSWORD') or ''
    if not password:
        print('[4] --full 건너뜀 (SITE_PASSWORD 환경변수 필요)')
        return
    print('[4] 실제 index.html — main() 끝까지 (조달 API 는 모의)')
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with tempfile.TemporaryDirectory() as d:
        idx = os.path.join(d, 'index.html')
        shutil.copy2(os.path.join(repo, 'index.html'), idx)
        before_bytes = open(idx, 'rb').read()
        data, _enc, _key = u.decrypt_page(before_bytes.decode('utf-8'), password)
        school = data['schools'][0]
        nm, region, contract = school[0], school[2] or school[1], '시험용-계약-20261202'
        sample_item = {
            'dmndInsttDivNm': '교육기관', 'prdctClsfcNo': '48101615',
            'cntrctDlvrReqDate': '20261202', 'cntrctDlvrReqNo': contract,
            'cntrctDlvrReqChgOrd': '00', 'prdctSno': '1', 'dminsttCd': 'TEST0001',
            'dtilPrdctClsfcNoNm': '식기세척기', 'prdctIdntNoNm': '식기세척기, 시험용 모델',
            'dminsttNm': nm, 'cntrctDlvrReqNm': contract, 'corpNm': '시험용 주식회사',
            'prdctUnit': 'EA', 'prdctQty': '1', 'prdctUprc': '1000', 'prdctAmt': '1000',
            'dminsttRgnNm': region,
        }
        real_fetch = u.fetch_window
        u.fetch_window = lambda *a, **k: ([dict(sample_item)], 1)
        os.environ.setdefault('DATA_GO_KR_KEY', 'test-key')
        cwd = os.getcwd()
        try:
            os.chdir(d)
            argv = sys.argv
            sys.argv = ['update_data.py', '--index', 'index.html']
            rc = u.main()
            sys.argv = argv
        finally:
            os.chdir(cwd)
            u.fetch_window = real_fetch
        print('  종료 코드:', rc)
        check(rc == 0, 'main() 정상 종료(0)')
        bdir = os.path.join(d, '.backup')
        files = u.backup_files(bdir)
        check(len(files) == 1, '백업 1개 생성 (%d개)' % len(files))
        if files:
            bpath = files[0][2]
            check(open(bpath, 'rb').read() == before_bytes,
                  '백업 내용 = 실행 전 index.html 그대로')
            check(os.path.getsize(bpath) == len(before_bytes), '백업 크기 %d bytes' % len(before_bytes))
        after_bytes = open(idx, 'rb').read()
        check(after_bytes != before_bytes, 'index.html 이 새로 암호화됨')
        new_data, _e, _k = u.decrypt_page(after_bytes.decode('utf-8'), password)
        check(len(new_data['schools']) >= len(data['schools']),
              '새 index.html 복호 OK · 학교 %d곳' % len(new_data['schools']))
        check((new_data.get('rows_src') or 0) > (data.get('rows_src') or 0),
              '신규 계약이 반영됨 (원자료 %s → %s)' % (data.get('rows_src'), new_data.get('rows_src')))

        # 2회차: 이미 들어 있는 계약뿐 → 파일·백업 모두 그대로
        before2 = open(idx, 'rb').read()
        n_before = len(u.backup_files(bdir))
        u.fetch_window = lambda *a, **k: ([dict(sample_item)], 1)
        try:
            os.chdir(d)
            argv = sys.argv
            sys.argv = ['update_data.py', '--index', 'index.html']
            rc2 = u.main()
            sys.argv = argv
        finally:
            os.chdir(cwd)
            u.fetch_window = real_fetch
        check(rc2 == 0, '2회차 정상 종료(0)')
        check(open(idx, 'rb').read() == before2, '2회차: 신규 0건이라 index.html 그대로')
        check(len(u.backup_files(bdir)) == n_before, '2회차: 불필요한 백업을 쌓지 않음')


def main():
    test_rotation()
    test_same_second_and_foreign()
    test_missing_index()
    if '--full' in sys.argv:
        test_full()
    print()
    if FAILS:
        print('실패 %d건:' % len(FAILS))
        for f in FAILS:
            print(' -', f)
        return 1
    print('모든 점검 통과')
    return 0


if __name__ == '__main__':
    sys.exit(main())
