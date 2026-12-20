"""單字朗讀音檔（GitHub Actions 定時執行；Colab 筆記本也可以手動跑同一支）

  python tts_audio.py check     只檢查：有幾個字還沒有音檔（不寫任何東西）
  python tts_audio.py run       用 Kokoro 產生缺少的音檔（美式 af_bella、英式 bf_isabella），寫進 Firestore audio/{id}

音檔編號和學生端 js/util.js 的 audioId() 一致：sha1(「聲音|小寫且空白合一的字」) 取前 24 碼。
已經有音檔的字不會重做；單字拼法改了就是新的編號，下次自動補做。
憑證：環境變數 GOOGLE_APPLICATION_CREDENTIALS 指到服務帳戶 JSON（workflow 從 GitHub Secrets 的 FIREBASE_SERVICE_ACCOUNT 寫出來）。
"""
import base64
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PROJECT = os.environ.get('FIREBASE_PROJECT', 'eng-3385e')
ROOT = f'projects/{PROJECT}/databases/(default)/documents'
API = 'https://firestore.googleapis.com/v1/'
VOICES = {'af_bella': 'a', 'bf_isabella': 'b'}  # 聲音 → Kokoro 語言代碼（a 美式、b 英式）
SPEED = 0.9
EXTRA = ['example']  # 學生設定頁試聽用的字
BUDGET_SEC = int(os.environ.get('BUDGET_SEC', str(5 * 3600)))
_creds = None


def token():
    global _creds
    import google.auth.transport.requests
    from google.oauth2 import service_account
    if _creds is None:
        _creds = service_account.Credentials.from_service_account_file(
            os.environ['GOOGLE_APPLICATION_CREDENTIALS'], scopes=['https://www.googleapis.com/auth/cloud-platform'])
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def call(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + token(), 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise RuntimeError(f'{method} {url.split("?")[0]} → HTTP {e.code}：{e.read()[:300].decode("utf-8", "replace")}')


def public(doc_id):
    d = call('GET', API + f'{ROOT}/public/' + urllib.parse.quote(doc_id))
    return json.loads(d['fields']['json']['stringValue']) if d and 'fields' in d else None


def norm(text):
    t = re.sub(r'\{\d+:([^}]*)\}', r'\1', str(text))
    t = re.sub(r'[\[\]]', '', t).strip().lower()
    return re.sub(r'\s+', ' ', t)


def audio_id(n, voice):
    return hashlib.sha1(f'{voice}|{n}'.encode('utf-8')).hexdigest()[:24]


def spoken(n):
    """念出來的文字：sth./sb. 這類縮寫念成完整的字（編號仍用原本的字）"""
    t = re.sub(r'\bsth\.?', 'something', n)
    t = re.sub(r'\bsb\.?', 'somebody', t)
    t = re.sub(r"\bone's\b", "one's", t)
    return t.replace('/', ' or ')


def all_words():
    cfg = public('config') or {}
    out = set(EXTRA)
    for u in cfg.get('customUnits', []):
        if u.get('type') != 'vocab':
            continue
        data = ((public('content_' + u['id']) or {}).get('data')) or {}
        for w in data.get('words', []):
            n = norm(w.get('word') or '')
            if n and len(n.split(' ')) <= 5:
                out.add(n)
    return sorted(out)


def missing(words):
    """[(字, 聲音, 編號)]：Firestore 還沒有的"""
    want = [(n, v, audio_id(n, v)) for n in words for v in VOICES]
    have = set()
    for i in range(0, len(want), 200):
        chunk = want[i:i + 200]
        res = call('POST', API + f'{ROOT}:batchGet', {'documents': [f'{ROOT}/audio/{x[2]}' for x in chunk], 'mask': {'fieldPaths': ['v']}})
        for r in res or []:
            if 'found' in r:
                have.add(r['found']['name'].rsplit('/', 1)[1])
    return [x for x in want if x[2] not in have]


def write(batch):
    writes = [{'update': {'name': f'{ROOT}/audio/{i}', 'fields': {
        'b': {'bytesValue': base64.b64encode(mp3).decode()}, 'w': {'stringValue': n}, 'v': {'stringValue': v}}}} for n, v, i, mp3 in batch]
    call('POST', API + f'{ROOT}:commit', {'writes': writes})


def run(todo):
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline
    t0 = time.time()
    pipes = {}
    batch, done = [], 0
    for n, v, i in todo:
        if time.time() - t0 > BUDGET_SEC:
            print(f'時間到，剩下 {len(todo) - done} 個下次再做')
            break
        lang = VOICES[v]
        if lang not in pipes:
            pipes[lang] = KPipeline(lang_code=lang, repo_id='hexgrad/Kokoro-82M')
        chunks = [a.numpy() if hasattr(a, 'numpy') else a for _, _, a in pipes[lang](spoken(n), voice=v, speed=SPEED)]
        if not chunks:
            print(f'  跳過（念不出來）：{n} / {v}')
            continue
        buf = io.BytesIO()
        sf.write(buf, np.concatenate(chunks), 24000, format='MP3', compression_level=0.6)
        batch.append((n, v, i, buf.getvalue()))
        done += 1
        if len(batch) >= 80:
            write(batch); batch = []
            print(f'  已寫入 {done} / {len(todo)}', flush=True)
    if batch:
        write(batch)
    print(f'完成：產生 {done} 個音檔，用了 {int(time.time() - t0)} 秒')


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'check'
    words = all_words()
    todo = missing(words)
    print(f'單字 {len(words)} 個 × {len(VOICES)} 種聲音；還沒有音檔：{len(todo)} 個')
    for n, v, _ in todo[:20]:
        print(f'  {n}（{v}）')
    if mode == 'run' and todo:
        run(todo)


if __name__ == '__main__':
    main()
