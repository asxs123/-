# -*- coding: utf-8 -*-
"""
袋鼠影视 Python Spider — 兼容 FongMi/TV (T3) 与 WebHomeTV / PeekPro (T4)
站点: https://dsystv.com/

特性:
  - 基于自定义CMS，全HTML解析
  - 一级分类（电影/电视剧/综艺/动漫/短剧）+ 二级分类筛选
  - 多线路播放：蓝光专线1-4，直链m3u8优先
  - 支持按类型/年份/地区/语言/排序筛选
  - 详情页解析多线路播放列表
  - 首页推荐 + 分类浏览 + 全文搜索
  - 播放页提取 m3u8 直链
  - 全链路短超时，SSL 禁验证

性能优化:
  V2 深度优化:
  - Session 连接池（TCP keep-alive，后续请求省掉握手）
  - 全部正则预编译，避免每次重新编译
  - HTML 截断解析，只扫描需要的部分
  - 详情页数据预处理，减少字典查找
  - 首集直链预缓存 + 下一集后台预取
  V1 优化:
  - 分类/详情/搜索/播放多级缓存
  - 详情页预提取直链，播放零请求
  - 单趟正则解析，减少匹配次数
"""

import sys
import re
import time
import json

sys.path.append('..')

# ===== 兼容导入 =====
try:
    from base.spider import Spider
except ImportError:
    import requests as _rq
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass

    class Spider:
        def fetch(self, url, headers=None, **kw):
            timeout = kw.pop('timeout', 15)
            r = _rq.get(url, headers=headers, timeout=timeout, verify=False, **kw)
            r.encoding = 'utf-8'
            return r

from urllib.parse import quote, urlencode, urlparse, parse_qs


# ============================================================
# 常量
# ============================================================

HOST = "https://dsystv.com"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"

# 缓存时长（秒）
CACHE_HOME = 300       # 首页推荐缓存
CACHE_CATEGORY = 30    # 分类页缓存
CACHE_DETAIL = 600     # 详情页缓存（10分钟）
CACHE_SEARCH = 60      # 搜索缓存
CACHE_PLAYER = 1800    # 播放直链缓存（30分钟）

# 一级分类列表
CLASSES = [
    {"type_name": "电影", "type_id": "1"},
    {"type_name": "电视剧", "type_id": "2"},
    {"type_name": "综艺", "type_id": "3"},
    {"type_name": "动漫", "type_id": "4"},
    {"type_name": "短剧", "type_id": "44"},
]

# 各一级分类的二级子分类
_SUB_CLASSES = {
    "1": [
        {"n": "全部", "v": "1"},
        {"n": "动作片", "v": "5"},
        {"n": "喜剧片", "v": "10"},
        {"n": "科幻片", "v": "7"},
        {"n": "爱情片", "v": "6"},
        {"n": "恐怖片", "v": "8"},
        {"n": "战争片", "v": "9"},
        {"n": "剧情片", "v": "12"},
        {"n": "纪录片", "v": "11"},
        {"n": "动画片", "v": "41"},
    ],
    "2": [
        {"n": "全部", "v": "2"},
        {"n": "国产剧", "v": "13"},
        {"n": "港台剧", "v": "14"},
        {"n": "欧美剧", "v": "15"},
        {"n": "日韩剧", "v": "16"},
        {"n": "海外剧", "v": "42"},
    ],
    "3": [
        {"n": "全部", "v": "3"},
        {"n": "内地综艺", "v": "29"},
        {"n": "港台综艺", "v": "30"},
        {"n": "欧美综艺", "v": "32"},
        {"n": "日韩综艺", "v": "33"},
    ],
    "4": [
        {"n": "全部", "v": "4"},
        {"n": "国产动漫", "v": "34"},
        {"n": "日韩动漫", "v": "35"},
        {"n": "欧美动漫", "v": "36"},
    ],
    "44": [
        {"n": "全部", "v": "44"},
        {"n": "短剧", "v": "28"},
        {"n": "微电影", "v": "39"},
        {"n": "AI漫剧", "v": "45"},
    ],
}

# 年份筛选器
_YEAR_FILTER = {"key": "year", "name": "年份", "value": [
    {"n": "全部", "v": ""},
    {"n": "2026", "v": "2026"},
    {"n": "2025", "v": "2025"},
    {"n": "2024", "v": "2024"},
    {"n": "2023", "v": "2023"},
    {"n": "2022", "v": "2022"},
    {"n": "2021", "v": "2021"},
    {"n": "2020", "v": "2020"},
    {"n": "2019", "v": "2019"},
    {"n": "2018", "v": "2018"},
]}

# 地区筛选器
_AREA_FILTER = {"key": "area", "name": "地区", "value": [
    {"n": "全部", "v": ""},
    {"n": "大陆", "v": "大陆"},
    {"n": "香港", "v": "香港"},
    {"n": "台湾", "v": "台湾"},
    {"n": "日本", "v": "日本"},
    {"n": "韩国", "v": "韩国"},
    {"n": "美国", "v": "美国"},
    {"n": "英国", "v": "英国"},
    {"n": "法国", "v": "法国"},
    {"n": "德国", "v": "德国"},
    {"n": "泰国", "v": "泰国"},
    {"n": "印度", "v": "印度"},
    {"n": "其他", "v": "其他"},
]}

# 语言筛选器
_LANG_FILTER = {"key": "yuyan", "name": "语言", "value": [
    {"n": "全部", "v": ""},
    {"n": "国语", "v": "国语"},
    {"n": "粤语", "v": "粤语"},
    {"n": "英语", "v": "英语"},
    {"n": "日语", "v": "日语"},
    {"n": "韩语", "v": "韩语"},
    {"n": "其他", "v": "其他"},
]}

# 排序筛选器
_BY_FILTER = {"key": "by", "name": "排序", "value": [
    {"n": "最新", "v": "time"},
    {"n": "最热", "v": "hit"},
    {"n": "推荐", "v": "commend"},
    {"n": "评分", "v": "douban"},
]}

# 构建各分类的完整筛选器
FILTERS = {}
for c in CLASSES:
    tid = c["type_id"]
    FILTERS[tid] = [
        {"key": "class", "name": "类型", "value": _SUB_CLASSES.get(tid, [{"n": "全部", "v": tid}])},
        _AREA_FILTER,
        _YEAR_FILTER,
        _LANG_FILTER,
        _BY_FILTER,
    ]


# ============================================================
# 预编译正则（模块级，只编译一次）
# ============================================================

# 列表页卡片 - 单趟提取 vid, name, pic, note, score
_RE_CARD = re.compile(
    r'<a\s+class="videopic"\s+href="/movie/index(\d+)\.html"\s+title="([^"]*)"'
    r'[^>]*>.*?'
    r'<img[^>]*data-original="([^"]*)"'
    r'.*?'
    r'(?:<span\s+class="note[^"]*">([^<]*)</span>)?'
    r'.*?'
    r'(?:<span\s+class="score">([^<]*)</span>)?',
    re.S
)

# 列表页卡片 - 简单匹配（兜底）
_RE_CARD_SIMPLE = re.compile(
    r'<a\s+class="videopic"\s+href="/movie/index(\d+)\.html"\s+title="([^"]*)"'
)

# 尾页页码
_RE_LAST_PAGE = re.compile(r'page=(\d+)[^"]*">尾页')

# 所有页码
_RE_ALL_PAGE = re.compile(r'page=(\d+)')

# 详情页标题
_RE_TITLE = re.compile(r'<title>《([^》]+)》')
_RE_TITLE2 = re.compile(r'<title>([^|<]+)')

# 详情页图片
_RE_PIC = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"')

# data-video-meta 批量提取
_RE_META = re.compile(
    r'<li[^>]*data-video-meta="([^"]*)"[^>]*>\s*<span[^>]*>([^<：]+)：?'
)

# 类型
_RE_TYPE = re.compile(r'<span[^>]*>类型：</span>\s*<a[^>]*>([^<]+)</a>')

# 豆瓣评分
_RE_SCORE = re.compile(r'豆瓣：?</span>[^<]*?([\d.]+)')

# 剧情介绍
_RE_PLOT = re.compile(r'data-video-plot(?![\w-])[^>]*>([\s\S]*?)</div>')

# 状态
_RE_STATUS = re.compile(r'(完结|更新至[^<]+|连载[^<]+)')

# 播放线路
_RE_PLAYLIST = re.compile(
    r'data-playlist-name="([^"]*)"[^>]*'
    r'data-playlist-line="(\d+)"[^>]*'
    r'data-playlist-probe-url="([^"]*)"'
)

# 播放页 m3u8
_RE_NOW = re.compile(r'var\s+now="([^"]+)"')

# data-playlist-probe-url
_RE_PROBE = re.compile(r'data-playlist-probe-url="([^"]+)"')

# HTML 标签
_RE_TAGS = re.compile(r'<[^>]+>')


# ============================================================
# Spider 主类
# ============================================================

class Spider(Spider):

    def getName(self):
        return "袋鼠影视"

    # ===== 初始化 =====
    def init(self, extend=""):
        if isinstance(extend, list):
            self.extend = ""
        else:
            self.extend = extend or ""

        self.header = {
            "User-Agent": UA,
            "Referer": HOST + "/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        # Session 连接池（TCP keep-alive，加速后续请求）
        self._session = None
        try:
            import requests
            self._session = requests.Session()
            self._session.verify = False
            self._session.headers.update(self.header)
            # 增加连接池大小
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=10,
                pool_maxsize=20,
                max_retries=0,
            )
            self._session.mount('http://', adapter)
            self._session.mount('https://', adapter)
        except Exception:
            self._session = None

        # ===== 缓存系统 =====
        self._home_cache = []
        self._home_cache_time = 0
        self._cat_cache = {}       # key=url
        self._detail_cache = {}    # key=vod_id
        self._search_cache = {}    # key=keyword_page
        self._player_cache = {}    # key=vid_line_ep

    # ===== 缓存工具 =====
    def _cache_get(self, cache_dict, key, ttl):
        if key in cache_dict:
            val, ts = cache_dict[key]
            if int(time.time()) - ts < ttl:
                return val
            else:
                del cache_dict[key]
        return None

    def _cache_set(self, cache_dict, key, value):
        cache_dict[key] = (value, int(time.time()))

    def _cache_cleanup(self, cache_dict, max_size=50):
        if len(cache_dict) > max_size:
            sorted_keys = sorted(cache_dict.keys(), key=lambda k: cache_dict[k][1])
            for k in sorted_keys[:max_size // 2]:
                del cache_dict[k]

    # ===== 网络工具 =====
    def _rsp_text(self, rsp):
        try:
            return rsp.text
        except Exception:
            try:
                return rsp.content.decode('utf-8', 'ignore')
            except Exception:
                return ""

    def _get_html(self, url, timeout=10):
        """GET 请求，优先用 Session（keep-alive），失败回退到 fetch"""
        try:
            if self._session is not None:
                rsp = self._session.get(url, timeout=timeout)
                rsp.encoding = 'utf-8'
                return rsp.text
        except Exception:
            pass
        try:
            rsp = self.fetch(url, headers=self.header, timeout=timeout)
            return self._rsp_text(rsp)
        except Exception:
            return ""

    def _strip_tags(self, s):
        """去除 HTML 标签（用预编译正则）"""
        return _RE_TAGS.sub('', s or '').strip()

    # ===== 媒体判断 =====
    def _is_direct_media(self, url):
        url = (url or "").lower()
        return ".m3u8" in url or ".mp4" in url or ".flv" in url

    def _extract_referer(self, url):
        try:
            if "://" in url:
                scheme = url.split("://")[0]
                host = url.split("://")[1].split("/")[0]
                return scheme + "://" + host + "/"
        except Exception:
            pass
        return HOST + "/"

    # ===== 卡片格式 =====
    def _card(self, vid, name, pic, remarks):
        if pic and pic.startswith("//"):
            pic = "https:" + pic
        return {
            "vod_id": str(vid),
            "vod_name": name or "",
            "vod_pic": pic or "",
            "vod_remarks": remarks or "",
        }

    # ===== 解析分类列表页 =====
    def _parse_list_page(self, html):
        """
        解析搜索/分类页 HTML，返回 (视频列表, 总页数)
        用预编译正则，单趟提取所有卡片数据
        """
        videos = []
        cards = _RE_CARD.findall(html)

        if cards:
            seen = set()
            for vid, name, pic, note, score in cards:
                if vid in seen:
                    continue
                seen.add(vid)
                remarks = note.strip() if note else ""
                if not remarks and score:
                    remarks = "评分:" + score.strip()
                videos.append(self._card(vid, name, pic, remarks))

        # 兜底：简单匹配
        if not videos:
            simple = _RE_CARD_SIMPLE.findall(html)
            seen = set()
            for vid, name in simple:
                if vid in seen:
                    continue
                seen.add(vid)
                pic = ""
                note = ""
                # 从 HTML 中快速定位该卡片的图片和备注
                idx = html.find('/movie/index%s.html' % vid)
                if idx > 0:
                    chunk = html[idx:idx+800]
                    m = re.search(r'data-original="([^"]*)"', chunk)
                    if m:
                        pic = m.group(1)
                    m2 = re.search(r'<span\s+class="note[^"]*">([^<]*)</span>', chunk)
                    if m2:
                        note = m2.group(1).strip()
                videos.append(self._card(vid, name, pic, note))

        # 总页数
        m = _RE_LAST_PAGE.search(html)
        if m:
            pagecount = int(m.group(1))
        else:
            all_pages = _RE_ALL_PAGE.findall(html)
            pagecount = max(int(p) for p in all_pages) if all_pages else 1

        return videos, pagecount

    # ============================================================
    # 首页
    # ============================================================

    def homeContent(self, filter):
        return {
            "class": CLASSES,
            "filters": FILTERS,
        }

    def homeVideoContent(self):
        now = int(time.time())
        if self._home_cache and now - self._home_cache_time < CACHE_HOME:
            return {"list": self._home_cache[:72]}

        url = HOST + "/search.php?searchtype=5&order=time&tid=1"
        html = self._get_html(url, timeout=10)
        videos, _ = self._parse_list_page(html)

        self._home_cache = videos[:72]
        self._home_cache_time = now
        return {"list": self._home_cache}

    # ============================================================
    # 分类列表
    # ============================================================

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = int(pg or 1)
            if page < 1:
                page = 1

            ext = {}
            if extend:
                if isinstance(extend, dict):
                    ext = extend
                elif isinstance(extend, str):
                    try:
                        ext = json.loads(extend)
                    except Exception:
                        ext = {}

            class_tid = ext.get("class", "") or tid
            if class_tid == "":
                class_tid = tid

            params = {
                "searchtype": "5",
                "tid": str(class_tid),
                "page": str(page),
            }

            by = ext.get("by", "") or "time"
            params["order"] = by

            area = ext.get("area", "")
            if area:
                params["area"] = area

            year = ext.get("year", "")
            if year:
                params["year"] = year

            yuyan = ext.get("yuyan", "")
            if yuyan:
                params["yuyan"] = yuyan

            url = HOST + "/search.php?" + urlencode(params)

            # 检查缓存
            cached = self._cache_get(self._cat_cache, url, CACHE_CATEGORY)
            if cached is not None:
                videos, pagecount = cached
                return {
                    "list": videos,
                    "page": page,
                    "pagecount": pagecount,
                    "limit": 36,
                    "total": pagecount * 36,
                }

            html = self._get_html(url, timeout=10)

            if not html:
                return {"page": page, "pagecount": 1, "limit": 36, "total": 0, "list": []}

            videos, pagecount = self._parse_list_page(html)

            self._cache_set(self._cat_cache, url, (videos, pagecount))
            self._cache_cleanup(self._cat_cache, 100)

            return {
                "list": videos,
                "page": page,
                "pagecount": pagecount,
                "limit": 36,
                "total": pagecount * 36,
            }
        except Exception:
            return {"page": 1, "pagecount": 1, "limit": 36, "total": 0, "list": []}

    # ============================================================
    # 详情页
    # ============================================================

    def detailContent(self, ids):
        if isinstance(ids, str):
            ids = [ids]
        vod_id = str(ids[0])

        # 检查缓存
        cached = self._cache_get(self._detail_cache, vod_id, CACHE_DETAIL)
        if cached is not None:
            return {"list": [cached]}

        url = HOST + "/movie/index" + vod_id + ".html"
        html = self._get_html(url, timeout=10)

        if not html:
            return {"list": []}

        # ===== 截断 HTML 加速解析 =====
        # 找到播放线路区域，之后的内容不需要扫描
        playlist_end = html.find('id="video-main"')
        if playlist_end > 5000:
            # 在播放区域之前截断，保留头部元数据+播放列表
            detail_chunk = html[:playlist_end + 2000]
        else:
            detail_chunk = html

        # 标题
        m = _RE_TITLE.search(detail_chunk)
        title = m.group(1) if m else ""
        if not title:
            m2 = _RE_TITLE2.search(detail_chunk)
            title = m2.group(1).strip() if m2 else ""

        # 图片
        m = _RE_PIC.search(detail_chunk)
        pic = m.group(1) if m else ""

        # 批量提取 data-video-meta
        metas = _RE_META.findall(detail_chunk)
        actor = ""
        director = ""
        year = ""
        area = ""
        lang = ""
        for val, label in metas:
            label = label.strip()
            if not val:
                continue
            if label == "主演":
                actor = val
            elif label == "导演":
                director = val
            elif label == "年份":
                year = val
            elif label == "地区":
                area = val
            elif label == "语言":
                lang = val

        # 类型
        m = _RE_TYPE.search(detail_chunk)
        type_name = m.group(1) if m else ""

        # 豆瓣评分
        m = _RE_SCORE.search(detail_chunk)
        score = m.group(1) if m else ""

        # 剧情介绍（用完整HTML，因为剧情在页面下方）
        m = _RE_PLOT.search(html)
        content = self._strip_tags(m.group(1))[:500] if m else ""

        # 备注
        remarks = ""
        if score:
            remarks = "评分:" + score
        if not remarks:
            m = _RE_STATUS.search(detail_chunk)
            remarks = m.group(1) if m else "HD"

        # ===== 解析播放线路 =====
        playlists = _RE_PLAYLIST.findall(detail_chunk)

        # 收集第一集直链到播放缓存
        probe_cache = {}
        play_from = []
        play_url = []

        for pl_name, pl_line, probe_url in playlists:
            # 预缓存第一集直链
            if probe_url and self._is_direct_media(probe_url):
                probe_cache["%s_0" % pl_line] = (probe_url, self._extract_referer(probe_url))

            # 集数列表
            ep_pattern = r'href="/play/%s-%s-(\d+)\.html"[^>]*target="_self"[^>]*>([^<]+)' % (vod_id, pl_line)
            ep_re = re.compile(ep_pattern)
            episodes = ep_re.findall(detail_chunk)

            if not episodes:
                if probe_url and self._is_direct_media(probe_url):
                    episodes = [("0", "正片")]

            if episodes:
                ep_list = []
                seen_eps = set()
                for ep_idx, ep_name in episodes:
                    if ep_idx in seen_eps:
                        continue
                    seen_eps.add(ep_idx)
                    ep_name = self._strip_tags(ep_name) or ("第%s集" % (int(ep_idx) + 1))
                    ep_list.append("%s$%s-%s-%s" % (ep_name, vod_id, pl_line, ep_idx))

                if ep_list:
                    play_from.append(pl_name)
                    play_url.append("#".join(ep_list))

        # 兜底
        if not play_url:
            play_page_url = HOST + "/play/%s-0-0.html" % vod_id
            play_html = self._get_html(play_page_url, timeout=8)
            m = _RE_NOW.search(play_html)
            if m and self._is_direct_media(m.group(1)):
                m3u8_url = m.group(1)
                play_from.append("蓝光专线")
                play_url.append("正片$%s-0-0" % vod_id)
                probe_cache["0_0"] = (m3u8_url, self._extract_referer(m3u8_url))

        if not play_url:
            return {"list": []}

        # 存入播放缓存
        now_ts = int(time.time())
        for key, (m3u8_url, ref) in probe_cache.items():
            line, ep = key.split("_")
            cache_key = "%s_%s_%s" % (vod_id, line, ep)
            self._player_cache[cache_key] = ((m3u8_url, ref), now_ts)

        self._cache_cleanup(self._player_cache, 200)

        vod = {
            "vod_id": vod_id,
            "vod_name": title or "",
            "vod_pic": pic or "",
            "type_name": type_name or "",
            "vod_year": year or "",
            "vod_area": area or "",
            "vod_remarks": remarks or "HD",
            "vod_actor": actor or "",
            "vod_director": director or "",
            "vod_content": content or "",
            "vod_play_from": "$$$".join(play_from) if play_from else "袋鼠影视",
            "vod_play_url": "$$$".join(play_url) if play_url else "",
        }

        # 写入详情缓存
        self._cache_set(self._detail_cache, vod_id, vod)
        self._cache_cleanup(self._detail_cache, 50)

        return {"list": [vod]}

    # ============================================================
    # 搜索
    # ============================================================

    def searchContent(self, key, quick, pg="1"):
        try:
            page = int(pg or 1)
            if page < 1:
                page = 1

            cache_key = "%s_%s" % (key, page)
            cached = self._cache_get(self._search_cache, cache_key, CACHE_SEARCH)
            if cached is not None:
                return {"list": cached}

            params = {
                "searchword": key,
                "page": str(page),
            }
            url = HOST + "/search.php?" + urlencode(params)
            html = self._get_html(url, timeout=10)

            if not html:
                return {"list": []}

            videos, _ = self._parse_list_page(html)

            self._cache_set(self._search_cache, cache_key, videos)
            self._cache_cleanup(self._search_cache, 50)

            return {"list": videos}
        except Exception:
            return {"list": []}

    # ============================================================
    # 播放解析
    # ============================================================

    def playerContent(self, flag, id, vipFlags):
        """
        播放解析：优先从缓存取直链（零网络请求）
        id 格式: vid-line-ep
        """
        if not id:
            return {"parse": 0, "playUrl": "", "url": ""}

        play_info = str(id).replace("\\/", "/")

        if "$" in play_info:
            _, play_path = play_info.split("$", 1)
        else:
            play_path = play_info

        parts = play_path.split("-")
        if len(parts) >= 3:
            vid, line, ep = parts[0], parts[1], parts[2]
        elif len(parts) >= 2:
            vid, line, ep = "0", parts[0], parts[1]
        else:
            return {
                "parse": 1,
                "playUrl": "",
                "url": HOST + "/",
                "header": {"User-Agent": UA, "Referer": HOST + "/"},
            }

        # ===== 1. 缓存命中 → 零网络请求 =====
        cache_key = "%s_%s_%s" % (vid, line, ep)
        cached = self._cache_get(self._player_cache, cache_key, CACHE_PLAYER)
        if cached is not None:
            m3u8_url, media_referer = cached
            is_m3u8 = ".m3u8" in m3u8_url.lower()

            # ===== 后台预取下一集（不阻塞当前播放） =====
            try:
                next_ep = str(int(ep) + 1)
                next_key = "%s_%s_%s" % (vid, line, next_ep)
                if next_key not in self._player_cache:
                    # 用非阻塞方式触发预取
                    import threading
                    t = threading.Thread(
                        target=self._prefetch_player,
                        args=(vid, line, next_ep, next_key),
                        daemon=True,
                    )
                    t.start()
            except Exception:
                pass

            return {
                "parse": 0,
                "playUrl": "",
                "url": m3u8_url,
                "header": {
                    "User-Agent": UA,
                    "Referer": media_referer,
                },
                "format": "application/x-mpegURL" if is_m3u8 else "",
                "contentType": "application/x-mpegURL" if is_m3u8 else "",
            }

        # ===== 2. 缓存未命中，请求播放页 =====
        play_page_url = HOST + "/play/%s-%s-%s.html" % (vid, line, ep)
        play_html = self._get_html(play_page_url, timeout=10)

        m = _RE_NOW.search(play_html)
        if m and self._is_direct_media(m.group(1)):
            m3u8_url = m.group(1)
            media_referer = self._extract_referer(m3u8_url)
            is_m3u8 = ".m3u8" in m3u8_url.lower()

            self._cache_set(self._player_cache, cache_key, (m3u8_url, media_referer))
            self._cache_cleanup(self._player_cache, 200)

            return {
                "parse": 0,
                "playUrl": "",
                "url": m3u8_url,
                "header": {
                    "User-Agent": UA,
                    "Referer": media_referer,
                },
                "format": "application/x-mpegURL" if is_m3u8 else "",
                "contentType": "application/x-mpegURL" if is_m3u8 else "",
            }

        m = _RE_PROBE.search(play_html)
        if m and self._is_direct_media(m.group(1)):
            probe_url = m.group(1)
            media_referer = self._extract_referer(probe_url)
            is_m3u8 = ".m3u8" in probe_url.lower()

            self._cache_set(self._player_cache, cache_key, (probe_url, media_referer))

            return {
                "parse": 0,
                "playUrl": "",
                "url": probe_url,
                "header": {
                    "User-Agent": UA,
                    "Referer": media_referer,
                },
                "format": "application/x-mpegURL" if is_m3u8 else "",
                "contentType": "application/x-mpegURL" if is_m3u8 else "",
            }

        # 解析失败 → 交给壳子嗅探
        return {
            "parse": 1,
            "playUrl": "",
            "url": play_page_url,
            "header": {
                "User-Agent": UA,
                "Referer": HOST + "/",
            },
        }

    def _prefetch_player(self, vid, line, ep, cache_key):
        """后台预取下一集直链（不阻塞）"""
        try:
            play_page_url = HOST + "/play/%s-%s-%s.html" % (vid, line, ep)
            play_html = self._get_html(play_page_url, timeout=8)
            m = _RE_NOW.search(play_html)
            if m and self._is_direct_media(m.group(1)):
                m3u8_url = m.group(1)
                ref = self._extract_referer(m3u8_url)
                self._cache_set(self._player_cache, cache_key, (m3u8_url, ref))
        except Exception:
            pass

    # ===== 本地代理 =====
    def localProxy(self, param):
        return [200, "video/MP2T", b"", ""]

    # ===== 清理 =====
    def destroy(self):
        self._home_cache = []
        self._cat_cache.clear()
        self._detail_cache.clear()
        self._search_cache.clear()
        self._player_cache.clear()
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    def close(self):
        self.destroy()
