"""游戏截图文本的归一化。"""
from __future__ import annotations

import re


def normalize(text: str) -> str:
    """去掉空格、标点、引号，便于把 OCR 结果和中文名对上。"""
    if not text:
        return ""
    text = str(text)
    text = re.sub(r"[\s\u3000]+", "", text)
    text = re.sub(r"[：:，,。.、·•\-—_/\\|()（）\[\]【】“”\"'‘’!！?？]", "", text)
    return text
