#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""배포된 페이지가 로컬 index.html 과 같은 암호문(ct)을 내려 주는지 확인한다.

- 로컬 index.html 의 `var ENC = {...}` 중 iv·ct 를 뽑아
- https://remake1021.github.io/school-kitchen/ 를 (캐시 방지 쿼리와 함께) 받아 비교한다.
- GitHub Pages 반영에는 보통 30초~2분이 걸리므로 --wait 초까지 다시 확인한다.
"""
import argparse
import re
import sys
import time
import urllib.request

URL = 'https://remake1021.github.io/school-kitchen/index.html'
ENC_RE = re.compile(r"var ENC = \{ver:'([^']*)', iter:(\d+), salt:'([^']*)', iv:'([^']*)', ct:'([^']*)'\};")


def enc_of(html):
    m = ENC_RE.search(html)
    return (m.group(4), m.group(5)) if m else (None, None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--index', default='index.html')
    ap.add_argument('--url', default=URL)
    ap.add_argument('--wait', type=int, default=0)
    a = ap.parse_args()

    want = enc_of(open(a.index, encoding='utf-8').read())
    deadline = time.time() + max(a.wait, 0)
    attempt = 0
    while True:
        attempt += 1
        try:
            req = urllib.request.Request('%s?cb=%d' % (a.url, int(time.time())),
                                         headers={'Cache-Control': 'no-cache'})
            got = enc_of(urllib.request.urlopen(req, timeout=60).read().decode('utf-8', 'replace'))
        except Exception as e:  # noqa: BLE001
            got = (None, str(e))
        ok = (got[0] == want[0] and got[1] == want[1])
        print('%s 시도 %d: %s' % (time.strftime('%H:%M:%S'), attempt, '일치' if ok else '아직 이전 판'),
              flush=True)
        if ok:
            print('배포 반영 확인 완료 (%d초)' % (time.time() - (deadline - a.wait)))
            return 0
        if time.time() >= deadline:
            print('배포 반영을 확인하지 못했습니다. Pages 빌드 상태를 확인하세요.', file=sys.stderr)
            return 1
        time.sleep(15)


if __name__ == '__main__':
    sys.exit(main())
