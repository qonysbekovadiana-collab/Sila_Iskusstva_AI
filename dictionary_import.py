import gzip
import json
import sqlite3
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'dictionary_data'

def normalize(word):
    return unicodedata.normalize('NFC', word).replace('\u0301', '').casefold().strip()

def build(source, target):
    temp = target.with_suffix('.building')
    if target.exists() or temp.exists():
        raise FileExistsError('База или временный файл уже существует; импорт остановлен.')
    count = 0
    try:
        with sqlite3.connect(temp) as db:
            db.execute('CREATE TABLE entries (word TEXT NOT NULL, key TEXT NOT NULL, pos TEXT, article TEXT NOT NULL)')
            db.execute('CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT)')
            batch = []
            with gzip.open(source, 'rt', encoding='utf-8') as stream:
                for line in stream:
                    d = json.loads(line)
                    if d.get('lang_code') != 'ru' or not isinstance(d.get('word'), str):
                        continue
                    if not any(s.get('glosses') for s in d.get('senses', [])):
                        continue
                    batch.append((d['word'], normalize(d['word']), d.get('pos'), json.dumps(d, ensure_ascii=False)))
                    count += 1
                    if len(batch) >= 2000:
                        db.executemany('INSERT INTO entries VALUES (?,?,?,?)', batch)
                        batch.clear()
                        if count % 20000 == 0: print(f'Импортировано статей: {count}', flush=True)
                db.executemany('INSERT INTO entries VALUES (?,?,?,?)', batch)
            if not count: raise ValueError('Не найдено русских словарных статей')
            db.execute('CREATE INDEX idx_word ON entries(key)')
            db.executemany('INSERT INTO metadata VALUES (?,?)', [('source','Русский Викисловарь / Kaikki'), ('source_url','https://kaikki.org/ruwiktionary/rawdata.html'), ('dump_date','2026-11-01')])
            db.commit()
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise ValueError('Ошибка проверки SQLite')
        temp.rename(target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    print(f'ГОТОВО: {count} статей. База: {target.name}')
    with sqlite3.connect(target) as db:
        for word in ('десница','чело','вдохновение'):
            rows = db.execute('SELECT article FROM entries WHERE key=?',(word,)).fetchall()
            print(word, ':', [s.get('glosses') for row in rows for s in json.loads(row[0]).get('senses',[])])

if __name__ == '__main__':
    build(ROOT / 'raw-wiktextract-data.jsonl.gz', ROOT / 'dictionary.db')
