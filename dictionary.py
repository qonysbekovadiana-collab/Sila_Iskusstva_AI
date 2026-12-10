import asyncio
import re
from datetime import datetime, date, timezone, timedelta
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from html import escape
import json
import sqlite3
import unicodedata
from pathlib import Path
from functools import lru_cache
from contextlib import closing
from urllib.parse import quote
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

DB = Path(__file__).resolve().parent / 'dictionary_data' / 'dictionary.db'
OPEN = '📖 Умный словарь'
SEARCH = '🔍 Найти значение слова'
BACK = '⬅️ Назад к произведениям'
MY = '📚 Мой словарь'
DAY = '🌟 Слово дня'
keyboard = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=SEARCH)], [KeyboardButton(text=MY)], [KeyboardButton(text=DAY)], [KeyboardButton(text=BACK)]], resize_keyboard=True)
sessions = set()
POS = {'noun':'существительное','verb':'глагол','adj':'прилагательное','adv':'наречие','pron':'местоимение','num':'числительное','prep':'предлог','conj':'союз','particle':'частица','intj':'междометие'}

@lru_cache(maxsize=256)
def lookup(key):
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True)) as db:
        rows = db.execute('SELECT article FROM entries WHERE key=?', (key,)).fetchall()
    return [json.loads(row[0]) for row in rows]

def normalize(text):
    return unicodedata.normalize('NFC', text).replace('\u0301', '').casefold().strip(' \t\n.,!?«»"')


@lru_cache(maxsize=1)
def morph_analyzer():
    import pymorphy3
    return pymorphy3.MorphAnalyzer()


def morphology_lookup(key):
    if not re.fullmatch(r'[а-яё]+(?:-[а-яё]+)*', key):
        return []
    try:
        morph = morph_analyzer()
    except ImportError:
        return []
    if not morph.word_is_known(key):
        return []
    found = []
    seen = {key}
    for parse in morph.parse(key):
        lemma = normalize(parse.normal_form)
        if lemma in seen:
            continue
        seen.add(lemma)
        rows = lookup(lemma) or lookup(lemma.replace('ё', 'е'))
        found.extend(rows)
    return found


def resolve(text):
    key = normalize(text)
    articles = lookup(key)
    if not articles and 'е' in key:
        for i, char in enumerate(key):
            if char == 'е':
                articles = lookup(key[:i] + 'ё' + key[i+1:])
                if articles:
                    break
    if not articles and 'ё' in key:
        articles = lookup(key.replace('ё', 'е'))
    if not articles:
        articles = morphology_lookup(key)
    # Follow explicit dictionary links for existing entries.
    expanded = list(articles)
    seen = {a.get('word') for a in articles}
    for a in articles:
        for sense in a.get('senses', []):
            for ref in sense.get('form_of', []):
                lemma = ref.get('word', '') if isinstance(ref, dict) else str(ref)
                if lemma and lemma not in seen:
                    seen.add(lemma)
                    expanded.extend(lookup(normalize(lemma)))
    return expanded


ABBREVIATIONS = {'устар.':'устаревшее', 'поэт.':'поэтическое', 'разг.':'разговорное', 'увелич.':'увеличительная форма', 'перен.':'в переносном значении', 'книжн.':'книжное', 'прост.':'просторечное', 'истор.':'историческое', 'спец.':'специальное', 'ирон.':'ироническое', 'тж.':'также'}

ABBREVIATIONS.update({'трад.-поэтическое':'традиционно-поэтическое','трад.-поэт.':'традиционно-поэтическое','высок.':'высокий стиль','публиц.':'публицистическое','рег.':'региональное','ед. ч.':'единственное число','мн. ч.':'множественное число','ед.ч.':'единственное число','мн.ч.':'множественное число','им. п.':'именительный падеж','вин. п.':'винительный падеж','диал.':'диалектное','неодуш.':'неодушевлённое','одуш.':'одушевлённое','редк.':'редкое','сниж.':'сниженный стиль','трад.':'традиционное'})

def expand_gloss(text):
    pattern = r'(?<!\w)(?:' + '|'.join(re.escape(k) for k in sorted(ABBREVIATIONS, key=len, reverse=True)) + r')(?!\w)'
    return re.sub(pattern, lambda m: ABBREVIATIONS[m.group()], text)

def combine_blocks(blocks):
    # Keep HTML tags intact and stay below Telegram's message limit.
    current = ''
    for block in blocks:
        if current and len(current) + len(block) + 2 > 3900:
            yield current
            current = ''
        current += ('\n\n' if current else '') + block
    if current:
        yield current


def proper(article):
    return article.get('pos') == 'name' or (article.get('word','')[:1].isupper() and any('имя' in ' '.join(x.get('glosses') or []).lower() for x in article.get('senses', [])))

def ranked(articles, key):
    def score(a):
        senses = a.get('senses', [])
        form = any(x.get('form_of') for x in senses)
        lexical = any(x.get('glosses') and not x.get('form_of') for x in senses)
        exact = normalize(a['word']) == key
        rare = any(re.search(r'\b(?:рег\.|мера веса|диал\.)', ' '.join(x.get('glosses') or [])) for x in senses)
        return (proper(a), not lexical, not exact, rare, form)
    return sorted(articles, key=score)

def format_articles(articles, key=None, full=False):
    if not articles: return []
    key = key or normalize(articles[0]['word'])
    ordered = ranked(articles, key)
    selected = ordered if full else ordered[:1]
    blocks = []
    for article in selected:
        word = article['word']
        lines = ['📖 <b>'+escape(word if full or normalize(word)==key else key)+'</b>', 'Часть речи: '+escape(POS.get(article.get('pos'), 'не указана'))]
        if not full and normalize(word)!=key:
            lines.append('Начальная форма: '+escape(word))
            for a in articles:
                if normalize(a['word']) != key: continue
                for sense in a.get('senses', []):
                    if any(normalize(r.get('word','') if isinstance(r,dict) else str(r))==normalize(word) for r in sense.get('form_of', [])):
                        gloss='; '.join(sense.get('glosses') or [])
                        if gloss: lines.append('Грамматическая форма: '+escape(expand_gloss(gloss[:350])))
                        break
                else: continue
                break
        n=0
        for sense in article.get('senses', []):
            gloss='; '.join(sense.get('glosses') or [])
            if gloss:
                n+=1
                lines.append(f'{n}. {escape(expand_gloss(gloss[:500]))}')
            if n>=5: break
        blocks.append('\n'.join(lines))
    words=list(dict.fromkeys(a['word'] for a in selected))
    source=' / '.join(f'<a href="https://ru.wiktionary.org/wiki/{quote(w,safe="")}">{escape(w)}</a>' for w in words)
    blocks.append(f'Источник: Викисловарь ({source}) / Kaikki · <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>')
    return blocks


async def handle(message):
    uid = message.from_user.id
    text = (message.text or '').strip()
    if text in (OPEN, SEARCH, '💡 Объяснить слово в контексте'):
        sessions.add(uid)
        await message.answer('📖 Введи русское слово или короткое выражение.', reply_markup=keyboard)
        return
    if text == MY:
        sessions.add(uid)
        await show_saved(message, uid, 0)
        return
    if text == DAY:
        sessions.add(uid)
        await show_day(message, uid)
        return
    word = text
    if not word.strip() or len(word)>100:
        await message.answer('Введи одно слово или короткое выражение.', reply_markup=keyboard)
        return
    try:
        articles = await asyncio.to_thread(resolve, word)
    except (sqlite3.Error, OSError, ValueError):
        await message.answer('Словарная база временно недоступна.', reply_markup=keyboard)
        return
    if not articles:
        await message.answer('Слово не найдено. Проверь написание или введи начальную форму.', reply_markup=keyboard)
        return
    save(uid, word, articles[:8])
    for block in combine_blocks(format_articles(articles[:8], normalize(word))):
        await message.answer(block, parse_mode='HTML', reply_markup=keyboard, disable_web_page_preview=True)
    if len(articles)>1:
        import hashlib
        token=hashlib.sha256(normalize(word).encode()).hexdigest()[:24]
        with closing(connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS details(uid INTEGER, token TEXT, key TEXT, PRIMARY KEY(uid,token))')
            db.execute('INSERT OR REPLACE INTO details VALUES(?,?,?)',(uid,token,normalize(word)))
        await message.answer('Есть другие словарные статьи.',reply_markup=inline([[('📖 Все значения','dict:all:'+token)]]))


# Personal data is stored separately from the read-only dictionary.
PERSONAL = DB.parent / 'personal.sqlite3'
TZ = timezone(timedelta(hours=5))
WORDS = 'благоговение внимать чело десница перст отрада доблесть сострадание созерцание вдохновение величие милосердие предание летопись обитель странник отечество усердие смирение негодование трепет благородство тщеславие великодушие прозрение раскаяние созвучие напев лира гармония'.split()

def connect():
    PERSONAL.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(PERSONAL)
    db.execute('CREATE TABLE IF NOT EXISTS saved(uid INTEGER, key TEXT, articles TEXT, PRIMARY KEY(uid,key))')
    db.execute('CREATE TABLE IF NOT EXISTS subscriptions(uid INTEGER PRIMARY KEY, enabled INTEGER, last_day TEXT)')
    db.commit()
    return db

def save(uid, word, articles):
    with closing(connect()) as db, db:
        db.execute('INSERT OR REPLACE INTO saved VALUES(?,?,?)', (uid, normalize(word), json.dumps(articles, ensure_ascii=False)))

def inline(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t,d in row] for row in rows])

async def show_saved(message, uid, page):
    with closing(connect()) as db:
        total = db.execute('SELECT count(*) FROM saved WHERE uid=?',(uid,)).fetchone()[0]
        page = max(0,min(page,max(0,(total-1)//5)))
        rows = db.execute('SELECT key,articles FROM saved WHERE uid=? ORDER BY key LIMIT 5 OFFSET ?', (uid,page*5)).fetchall()
    lines = [f'📚 <b>Мой словарь</b>\nВсего слов: {total}']
    for key, raw in rows:
        articles = json.loads(raw)
        gloss = next(('; '.join(s.get('glosses') or []) for a in ranked(articles,key) for s in a.get('senses',[]) if s.get('glosses') and not s.get('form_of')), 'Смотри словарную статью.')
        lines.append(f'<b>{escape(key)}</b> — {escape(expand_gloss(gloss[:220]))}\n<a href="https://ru.wiktionary.org/wiki/{quote(key,safe="")}">Викисловарь</a> / Kaikki · CC BY-SA 4.0')
    nav=[]
    if page: nav.append(('◀️',f'dict:page:{page-1}'))
    if (page+1)*5<total: nav.append(('▶️',f'dict:page:{page+1}'))
    await message.answer('\n\n'.join(lines) if total else lines[0]+'\nНайди первое слово, чтобы пополнить словарь.', parse_mode='HTML', reply_markup=inline([nav]) if nav else keyboard, disable_web_page_preview=True)

def daily(day):
    for offset in range(len(WORDS)):
        word=WORDS[(day.toordinal()+offset)%len(WORDS)]
        articles=resolve(word)
        if articles: return word,articles
    raise ValueError('No daily words in database')

async def send_day(bot, uid, day):
    word, articles = await asyncio.to_thread(daily,day)
    block='\n\n'.join(format_articles(articles,word))
    await bot.send_message(uid,'🌟 <b>Слово дня</b>\n\n'+block,parse_mode='HTML',disable_web_page_preview=True,reply_markup=inline([[('➕ Добавить в мой словарь','dict:add:'+day.isoformat())],[('🔕 Отключить рассылку','dict:off')]]))

async def show_day(message, uid):
    with closing(connect()) as db:
        row=db.execute('SELECT enabled FROM subscriptions WHERE uid=?',(uid,)).fetchone()
    enabled=bool(row and row[0])
    await message.answer('🌟 Слово дня\nЕжедневно в 09:00 (Казахстан).\nРассылка '+('включена.' if enabled else 'выключена.'),reply_markup=inline([[('🔕 Отключить' if enabled else '🔔 Включить','dict:off' if enabled else 'dict:on')],[('📖 Показать сегодняшнее слово','dict:today')]]))

async def callback(event):
    uid=event.from_user.id
    action=event.data.split(':')
    try:
        if action[1]=='all':
            with closing(connect()) as db:
                db.execute('CREATE TABLE IF NOT EXISTS details(uid INTEGER, token TEXT, key TEXT, PRIMARY KEY(uid,token))')
                row=db.execute('SELECT key FROM details WHERE uid=? AND token=?',(uid,action[2])).fetchone()
            if not row:
                await event.answer('Найди слово заново.',show_alert=True); return
            articles=await asyncio.to_thread(resolve,row[0])
            for block in combine_blocks(format_articles(articles[:8],row[0],full=True)):
                await event.message.answer(block,parse_mode='HTML',disable_web_page_preview=True)
        elif action[1]=='page': await show_saved(event.message,uid,int(action[2]))
        elif action[1] in ('on','off'):
            with closing(connect()) as db, db:
                db.execute('INSERT INTO subscriptions VALUES(?,?,NULL) ON CONFLICT(uid) DO UPDATE SET enabled=excluded.enabled',(uid,int(action[1]=='on')))
            await event.message.answer('Рассылка включена.' if action[1]=='on' else 'Рассылка отключена.',reply_markup=keyboard)
        elif action[1]=='today': await send_day(event.bot,uid,datetime.now(TZ).date())
        elif action[1]=='add':
            word,articles=await asyncio.to_thread(daily,date.fromisoformat(action[2]))
            save(uid,word,articles)
            await event.answer('Слово сохранено!'); return
        await event.answer()
    except Exception as exc:
        print('Dictionary callback:',type(exc).__name__)
        await event.answer('Не удалось выполнить действие.',show_alert=True)

async def daily_loop(bot):
    while True:
        try:
            now=datetime.now(TZ); day=now.date().isoformat()
            if now.hour>=9:
                with closing(connect()) as db:
                    users=db.execute('SELECT uid FROM subscriptions WHERE enabled=1 AND (last_day IS NULL OR last_day<>?)',(day,)).fetchall()
                for (uid,) in users:
                    try:
                        await send_day(bot,uid,now.date())
                        with closing(connect()) as db, db:
                            db.execute('UPDATE subscriptions SET last_day=? WHERE uid=?',(day,uid))
                    except Exception as exc:
                        print('Daily delivery:',type(exc).__name__)
                    await asyncio.sleep(0.1)
        except Exception as exc:
            print('Daily loop:',type(exc).__name__)
        await asyncio.sleep(60)
