"""Which language to answer in. Left to itself, the model sometimes answered English messages in Hinglish."""

import re

# Common Hindi words in English letters that are not also English words.
_HINDI = set("""hai hain kya kuch mujhe humko chahiye karo kardo karna nahi nahin aur bhai yaar khana khane teekha tikha meetha
sasta jaldi andar wala wali haan theek thik accha acha bhookh lagi mangwa mangao mangwao dedo hata hatao rehne ruko thoda
zyada bhi mera mere liye aaj abhi wahi""".split())


def of(message: str) -> str | None:
    if re.search(r"[\u0900-\u097F]", message):
        return "Hindi, in Devanagari script"
    words = re.findall(r"[a-z]+", message.lower())
    if _HINDI & set(words):
        return "Hinglish (Hindi in English letters)"
    return "English" if len(words) > 1 and message.isascii() else None


def to_answer_in(messages: list[str]) -> str:
    """The newest message decides. A short one such as "ok" or "2" keeps the language of the one before it."""
    return next((found for m in reversed(messages) if (found := of(m))), "the language of the user's newest message")
