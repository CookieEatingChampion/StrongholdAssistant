"""Opt-in explanation only. The policy order and all actions are immutable."""
import json
import os
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def explain(context, choices):
    url = os.environ.get("STRONGHOLD_ADVISOR_URL", "")
    model = os.environ.get("STRONGHOLD_ADVISOR_MODEL", "")
    key = os.environ.get("STRONGHOLD_ADVISOR_KEY")
    parsed = urlsplit(url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not model or not parsed.hostname or parsed.username is not None or parsed.query or
            parsed.fragment or not (parsed.scheme == "https" or local and parsed.scheme == "http")):
        raise ValueError("model configuration")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    prompt = ("你是卫戍解说员。候选已经按决策顺序排列，只解释首选与备选的取舍。"
              "依据已有事实，用一句简短中文说明主要收益和机会成本，不猜模型动机，不给新指令，"
              "不改排序，不写数字、价格、胜率、链接。仅输出 JSON 对象，唯一字段为 explanation。")
    body = dict(model=model, temperature=0, response_format={"type":"json_object"},
                messages=[dict(role="system", content=prompt),
                          dict(role="user", content=json.dumps(dict(scene=context, plans=choices),ensure_ascii=False))])
    req = Request(url, data=json.dumps(body).encode(), headers=headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=9) as response:
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("response size")
    decision = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
    if not isinstance(decision,dict) or set(decision)!={"explanation"}:
        raise ValueError("unexpected response")
    sentence = decision["explanation"]
    if not isinstance(sentence,str) or not 5<=len(sentence.strip())<=120 or any(
            c.isdigit() or c in "\r\n<>/%" for c in sentence):
        raise ValueError("unsafe explanation")
    return sentence.strip()
