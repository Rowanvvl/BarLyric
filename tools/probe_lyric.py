import json, urllib.request, urllib.parse

H = {"User-Agent": "Mozilla/5.0", "Referer": "https://y.qq.com/"}

def get(url, data=None, headers=H):
    req = urllib.request.Request(url, data=data, headers=headers)
    return urllib.request.urlopen(req, timeout=8).read().decode("utf-8")

q = "夜曲 周杰伦"
r = json.loads(get("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?" + urllib.parse.urlencode({"key": q, "format": "json"})))
print(r["data"]["song"]["itemlist"])
mid = r["data"]["song"]["itemlist"][0]["mid"]
lr = json.loads(get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?" + urllib.parse.urlencode(
    {"songmid": mid, "format": "json", "nobase64": 1, "g_tk": 5381})))
print(lr.get("lyric", "")[:300])
print("trans:", repr(lr.get("trans", "")[:100]))

# 带翻译的英文歌测试
r = json.loads(get("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?" + urllib.parse.urlencode({"key": "Yesterday Once More Carpenters", "format": "json"})))
print(r["data"]["song"]["itemlist"][:2])
mid = r["data"]["song"]["itemlist"][0]["mid"]
lr = json.loads(get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?" + urllib.parse.urlencode(
    {"songmid": mid, "format": "json", "nobase64": 1, "g_tk": 5381})))
print("trans:", repr(lr.get("trans", "")[:300]))

h2 = {"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com/"}
print(get("https://music.163.com/api/song/lyric?id=383030939&lv=1&tv=-1", headers=h2)[:300])
