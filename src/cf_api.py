import time, requests

BASE = "https://codeforces.com/api"

class CF:
    def __init__(self, delay=2, timeout=20, retries=3):
        self.delay, self.timeout, self.retries = delay, timeout, retries

    def call(self, method, **params):
        for attempt in range(self.retries):
            try:
                time.sleep(self.delay)  # tránh bị chặn
                r = requests.get(f"{BASE}/{method}", params=params, timeout=self.timeout)
                data = r.json()
                if data.get("status") == "OK":
                    return data["result"]
                raise RuntimeError(data.get("comment", "API error"))
            except Exception:
                if attempt == self.retries - 1:
                    raise
                time.sleep(2 ** attempt * 2)

    def user_info(self, handle):
        return self.call("user.info", handles=handle)[0]

    def all_submissions(self, handle, page=500, max_pages=10):
        subs, start = [], 1                      # "from" bắt đầu từ 1
        for _ in range(max_pages):
            part = self.call("user.status", handle=handle, **{"from": start, "count": page})
            subs += part
            if len(part) < page:
                break
            start += page
        return subs

    def problemset(self):
        return self.call("problemset.problems")["problems"]