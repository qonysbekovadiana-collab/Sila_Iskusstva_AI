"""Помощь ученику через локальную модель, без OpenAI API."""
import re
from local_ai import ask_text, LocalAIError


def clean_answer(raw: str) -> str:
    # Некоторые модели возвращают рассуждения прямо в поле ответа.
    closing = list(re.finditer(r'</think\s*>', raw, flags=re.I))
    if closing:
        raw = raw[closing[-1].end():]
    # Незавершённое рассуждение не отправляем ученику.
    raw = re.split(r'<think\b[^>]*>', raw, maxsplit=1, flags=re.I)[0]
    return raw.replace('**', '').replace('```', '').strip()


async def ask_ai(question: str) -> str:
    context_mode = question.lstrip().lower().startswith('объясни значение слова в предложении')
    style = (
        'Объясни значение слова именно в данном предложении в 5–6 простых '
        'предложениях (если необходимо, немного больше). Объясни непонятные '
        'термины, опираясь на данные словаря. При необходимости приведи '
        'короткий собственный пример, явно обозначив его как пример. '
        'Не повторяй весь словарь или исходный запрос. '
        if context_mode else 'Отвечай кратко и понятно. '
    )
    try:
        raw = await ask_text(
            'Ты — помощник восьмиклассника по литературе. Отвечай по-русски. '
            + style +
            'Показывай только готовый ответ, без рассуждений, технических тегов '
            'и Markdown-разметки. Используй только предоставленные сведения; '
            'если информации недостаточно, честно скажи об этом. '
            'Не придумывай цитаты и факты.\n\n' + question
        )
        answer = clean_answer(raw)
        if not answer:
            return '⚠️ Не удалось сформировать готовое объяснение. Попробуй ещё раз.'
        return answer
    except LocalAIError as exc:
        return '⚠️ ' + str(exc)
