import asyncio
import fcntl
import json
import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from dotenv import load_dotenv
from ai_helper import ask_ai
import dictionary as smart_dictionary

BASE_DIR = Path(__file__).resolve().parent
# Получаем секретный токен из файла .env рядом с ботом
load_dotenv(BASE_DIR / ".env")
TOKEN = os.getenv("BOT_TOKEN")

# Загружаем информацию о произведениях
with (BASE_DIR / "works.json").open("r", encoding="utf-8") as file:
    works = json.load(file)["works"]
# Создаём бота
dp = Dispatcher()
dp.callback_query.register(smart_dictionary.callback, lambda event: bool(event.data) and event.data.startswith("dict:"))

# Кнопки Telegram
# Главное меню с произведениями
menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Моцарт и Сальери")],
        [KeyboardButton(text="Старый повар")],
        [KeyboardButton(text="Музыка старого дома")],
        [KeyboardButton(text="Кюйши")],
        [KeyboardButton(text=smart_dictionary.OPEN)]
    ],
    resize_keyboard=True
)
# Меню выбранного произведения
work_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📖 Содержание"),
         KeyboardButton(text="👥 Герои")],
        [KeyboardButton(text="✍️ Об авторе"),
         KeyboardButton(text="📚 Литературные понятия")],
        [KeyboardButton(text="💡 Сочинение"),
         KeyboardButton(text="🤖 Спросить ИИ")],
        [KeyboardButton(text="🔗 Читать произведение")],
        [KeyboardButton(text="⬅️ Назад к произведениям")]
    ],
    resize_keyboard=True
)
# Ссылки на тексты: для «Кюйши» — страница хрестоматии с отрывком.
# Для любой книги ссылку можно переопределить полем read_url в works.json.
READ_URLS = {
    "Моцарт и Сальери": "https://www.culture.ru/poems/5568/mocart-i-saleri",
    "Старый повар": "https://azbyka.ru/fiction/staryj-povar-paustovskij/",
    "Музыка старого дома": "https://www.pereplet.ru/podiem/n8-07/Ekimov.shtml",
    "Кюйши": "https://iliasalemi.zhetysu.edu.kz/wp-content/uploads/2025/06/%D0%98%D0%BB%D1%8C%D1%8F%D1%81%D0%BE%D0%B2%D0%B5%D0%B4%D0%B5%D0%BD%D0%B8%D0%B5-%D1%85%D1%80%D0%B5%D1%81%D1%82%D0%BE%D0%BC%D0%B0%D1%82%D0%B8%D1%8F.pdf#page=177",
}


def reading_link(work: dict) -> str | None:
    # read_url можно настроить для каждого произведения отдельно в works.json.
    from urllib.parse import urlparse
    url = work.get("read_url") or READ_URLS.get(work["title"])
    if not isinstance(url, str):
        return None
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.netloc else None


# Запоминаем выбранное произведение каждого ученика
selected_works = {}
# Словарь литературных терминов
theory = {
    "драма": "Произведение, предназначенное для постановки на сцене.",
    "монолог": "Речь одного героя, в которой он выражает свои мысли.",
    "ремарка": "Авторское пояснение в пьесе.",
    "интерьер": "Описание внутреннего пространства помещения.",
    "метафора": "Скрытое образное сравнение.",
    "олицетворение": "Наделение неживых предметов человеческими свойствами.",
    "эпитет": "Образное определение.",
    "легенда": "Рассказ о прошлом, соединяющий реальные события и вымысел."
}
# Главное меню ученика
@dp.message(CommandStart())
@dp.message(Command("works"))
async def start(message: Message):
    user_id = message.from_user.id
    smart_dictionary.sessions.discard(user_id)
    selected_works.pop(user_id, None)
    await message.answer(
        "👋 Привет! Я — Сила искусства AI.\n\n"
        "Помогу изучать литературу и понимать незнакомые слова.\n\n"
        "Выбери нужный раздел:", reply_markup=menu)

@dp.message(Command("version"))
async def version(message: Message):
    await message.answer("Сила искусства AI · Умный словарь · Ученический режим")

@dp.callback_query(lambda event: bool(event.data) and event.data.startswith("teacher_"))
async def retired_callback(event: CallbackQuery):
    await event.answer("Этот раздел отключён. Отправь /start.", show_alert=True)


# Обрабатываем сообщения
@dp.message()
async def answer(message: Message):
    text = message.text or ""
    user_id = message.from_user.id

    if text in {"🏠 Главное меню", "🎓 Я ученик", "👩‍🏫 Я учитель", "⬅️ Назад к произведениям", "📚 Произведения", "📝 Создать СОР", "📚 Создать СОЧ", "📄 Создать вопросы по PDF", "/myid"}:
        smart_dictionary.sessions.discard(user_id)
        selected_works.pop(user_id, None)
        await message.answer("📚 Выбери нужный раздел:", reply_markup=menu)
        return

    if text in {smart_dictionary.OPEN, smart_dictionary.SEARCH, smart_dictionary.MY, smart_dictionary.DAY} or user_id in smart_dictionary.sessions:
        await smart_dictionary.handle(message)
        return
    if text.endswith("Назад к произведениям"):
        selected_works.pop(message.from_user.id, None)
        await message.answer(
            "📚 Выбери другое произведение:",
            reply_markup=menu
        )
        return
    # Старые кнопки из сообщений до обновления больше не открывают эти разделы.
    if text in {"📝 Тест", "🎮 Игры"}:
        await message.answer(
            "Эти разделы убраны из бота. Выбери другую функцию:",
            reply_markup=work_menu if user_id in selected_works else menu,
        )
        return

    if text == "📚 Произведения":
        await message.answer("📚 Выбери произведение:", reply_markup=menu)
        return
    if text == "💡 Сочинение":
        chosen_id = selected_works.get(message.from_user.id)

        for work in works:
            if work["id"] == chosen_id:
                result = (
                    f"💡 Сочинение по произведению "
                    f"«{work['title']}»\n\n"
                    f"📌 Тема: {work['theme']}\n\n"
                    "📝 План сочинения:\n\n"
                    "1. Введение: представь автора и произведение.\n"
                    "2. Основная часть: расскажи о героях "
                    "и главной проблеме.\n"
                    "3. Приведи примеры из произведения.\n"
                    "4. Заключение: вырази своё мнение.\n\n"
                    f"💭 Главная идея: {work['idea']}\n\n"
                    "✍️ Попробуй написать своё сочинение "
                    "по этому плану."
                )

                await message.answer(
                    result,
                    reply_markup=work_menu
                )
                return

        await message.answer(
            "Сначала выбери произведение:",
            reply_markup=menu
        )
        return
    if text == "🤖 Спросить ИИ":
        chosen_id = selected_works.get(message.from_user.id)

        work = next(
            (w for w in works if w["id"] == chosen_id),
            None
        )

        if work is None:
            await message.answer(
                "Сначала выбери произведение:",
                reply_markup=menu
            )
            return

        await message.answer(
            f"🤖 Задай вопрос по произведению "
            f"«{work['title']}».\n\n"
            "Например: почему герой так поступил?\n\n"
            "Напиши свой вопрос сообщением.",
            reply_markup=work_menu
        )
        return
    if text == "👥 Герои":
        chosen_id = selected_works.get(message.from_user.id)

        for work in works:
            if work["id"] == chosen_id:
                result = f"👥 Герои «{work['title']}»:\n\n"

                for hero in work["characters"]:
                    result += (
                        f"• {hero['name']} — "
                        f"{hero['description']}\n\n"
                    )

                await message.answer(
                    result,
                    reply_markup=work_menu
                )
                return

        await message.answer(
            "Сначала выбери произведение:",
            reply_markup=menu
        )
        return
    if text == "✍️ Об авторе":
        chosen_id = selected_works.get(message.from_user.id)

        for work in works:
            if work["id"] == chosen_id:
                result = (
                    f"✍️ Автор: {work['author']}\n\n"
                    f"{work.get('about_author', 'Информация пока не добавлена.')}"
                )
                if work.get("extra_info"):
                    result += (
                        "\n\n📚 Дополнительные сведения:\n"
                        + work["extra_info"]
                    )

                if work.get("source_url"):
                    result += (
                        "\n\n🌐 Источник:\n"
                        + work["source_url"]
                    )
                await message.answer(
                    result,
                    reply_markup=work_menu
                )
                return

        await message.answer(
            "Сначала выбери произведение:",
            reply_markup=menu
        )
        return
    if text == "🔗 Читать произведение":
        chosen_id = selected_works.get(user_id)
        work = next((w for w in works if w["id"] == chosen_id), None)
        if work is None:
            await message.answer("Сначала выбери произведение:", reply_markup=menu)
            return
        url = reading_link(work)
        if not url:
            await message.answer(
                "Для этого произведения ссылка на текст пока не добавлена. "
                "Можешь прочитать краткое содержание здесь через кнопку 📖 Содержание.",
                reply_markup=work_menu,
            )
            return
        button = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📖 Открыть текст произведения", url=url)
        ]])
        await message.answer(
            f"🔗 «{work['title']}»\n\nНажми кнопку, чтобы открыть текст на сайте:",
            reply_markup=button,
        )
        return

    if text == "📖 Содержание":
        chosen_id = selected_works.get(user_id)
        work = next((w for w in works if w["id"] == chosen_id), None)
        if work is None:
            await message.answer("Сначала выбери произведение:", reply_markup=menu)
            return
        result = (
            f"📖 {work['title']}\n\n"
            f"📚 Краткое содержание:\n{work['summary']}\n\n"
            f"🎯 Тема: {work['theme']}\n\n"
            f"💡 Идея: {work['idea']}\n\n"
            f"❓ Проблема: {work.get('problem', 'Не указана')}"
        )
        await message.answer(result, reply_markup=work_menu)
        url = reading_link(work)
        if url:
            await message.answer(
                "📖 Читать произведение полностью:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="🔗 Открыть текст", url=url)
                ]]),
            )
        return

    if text in {"📚 Литературные понятия", "📚 Теория"}:
        chosen_id = selected_works.get(user_id)
        work = next((w for w in works if w["id"] == chosen_id), None)
        if work is None:
            await message.answer("Сначала выбери произведение:", reply_markup=menu)
            return
        result = f"📚 Литературные понятия: {work['title']}\n\n"
        terms = work.get("terms", [])
        if not terms:
            result += "Термины пока не добавлены."
        else:
            for term in terms:
                description = theory.get(term.lower(), "Определение пока не добавлено.")
                result += f"📖 {term.capitalize()}\n{description}\n\n"
        await message.answer(result, reply_markup=work_menu)
        return

    for work in works:
        if text == work["title"]:
            selected_works[message.from_user.id] = work["id"]

            await message.answer(
                f"📖 Ты выбрал произведение «{work['title']}».\n\n"
                "Что хочешь изучить?",
                reply_markup=work_menu
            )
            return
              

    if not text.strip():
        await message.answer("Напиши свой вопрос текстом.")
        return

    chosen_id = selected_works.get(message.from_user.id)

    work = next(
        (w for w in works if w["id"] == chosen_id),
        None
    )

    if work is None:
        await message.answer(
            "Сначала выбери произведение:",
            reply_markup=menu
        )
        return

    question_for_ai = (
        f"Произведение: {work['title']}\n"
        f"Автор: {work['author']}\n"
        f"Содержание: {work['summary']}\n"
        f"Тема: {work['theme']}\n"
        f"Идея: {work['idea']}\n"
        f"Дополнительные сведения: {work.get('extra_info', 'Нет')}\n"
        f"Источник: {work.get('source_url', 'Не указан')}\n\n"
        "Отвечай понятно для ученика 8 класса. "
        "Учитывай выбранное произведение. "
        "Не придумывай факты и цитаты.\n\n"
        f"Вопрос ученика: {text}"
    )

    response = await ask_ai(question_for_ai)
    await message.answer(response, reply_markup=work_menu)

# Запускаем бота
async def main():
    lock_file = (BASE_DIR / ".bot.lock").open("a+")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("⚠️ Бот уже запущен на этом MacBook. Не запускай вторую копию.")
        return
    if not TOKEN:
        raise RuntimeError("Не найден BOT_TOKEN в файле .env")

    bot = Bot(token=TOKEN)
    print("Бот запущен!")
    daily_task = asyncio.create_task(smart_dictionary.daily_loop(bot))
    try:
        await dp.start_polling(bot)
    finally:
        daily_task.cancel()
        await asyncio.gather(daily_task, return_exceptions=True)

if __name__ == "__main__":
    asyncio.run(main())
