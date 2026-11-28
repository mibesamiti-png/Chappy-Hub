"""Local, user-controlled prompt queue. No browser access or sending."""
import json
import re
from urllib.parse import urlsplit
from app.storage.atomic import atomic_text


def chat_key(url):
    u = urlsplit(url or '')
    if u.scheme != 'https' or u.netloc.lower() != 'chatgpt.com':
        return None
    # Both ordinary chats and project/GPT conversations; not home or project overview.
    m = re.search(r'/c/([A-Za-z0-9_-]+)/?$', u.path)
    return f'https://chatgpt.com/c/{m[1]}' if m else None


class ManualQueue:
    def __init__(self, path):
        self.path = path

    def _load(self):
        if not self.path.exists():
            return {}
        value = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('指示キューの形式が不正です')
        for key, row in value.items():
            if (chat_key(key) != key or not isinstance(row, dict)
                    or not isinstance(row.get("prompts"), list)
                    or not row["prompts"]
                    or any(not isinstance(p, str) or not p.strip() for p in row["prompts"])
                    or type(row.get("index")) is not int
                    or not 0 <= row["index"] <= len(row["prompts"])):
                raise ValueError("指示キューの内容が不正です")
        return value

    def _save(self, data):
        atomic_text(self.path, json.dumps(data, ensure_ascii=False, indent=2))

    def get(self, url):
        key = chat_key(url)
        return self._load().get(key) if key else None

    def create(self, url, prompt='', sequence=None, count=1, replace=False):
        key = chat_key(url)
        if not key:
            raise ValueError('先に既存のChatGPT会話を開いてください。')
        prompts = [str(x).strip() for x in (sequence or [prompt] * max(1, min(50, int(count))))]
        if not prompts or len(prompts) > 200 or any(not p for p in prompts):
            raise ValueError('空でない指示を1〜200件入力してください。')
        data = self._load()
        if key in data and data[key]['index'] < len(data[key]['prompts']) and not replace:
            raise ValueError('未完了のキューがあります。')
        data[key] = {'prompts': prompts, 'index': 0}
        self._save(data)

    def current(self, url):
        row = self.get(url)
        return row['prompts'][row['index']] if row and row['index'] < len(row['prompts']) else None

    def advance(self, url):
        key = chat_key(url)
        data = self._load()
        row = data.get(key)
        if not row or row['index'] >= len(row['prompts']):
            return False
        row['index'] += 1
        self._save(data)
        return True

    def clear(self, url):
        key = chat_key(url)
        data = self._load()
        if key in data:
            del data[key]
            self._save(data)
