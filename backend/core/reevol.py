"""Supplier directory lookups for the Finder tab.

This module owns every concern that touches the upstream directory: the key,
timeouts, throttling, caching, response normalisation and error mapping. The
router only calls ``find_suppliers`` and renders what comes back.

The key is read from the backend environment only. It is never written into a
response, never logged (logs carry the request, never the credential) and
never reaches the browser. The read endpoints work without a key too; the key
only raises the anonymous rate limit.

Errors are raised as ``ReevolError`` with an HTTP status for routing:

    400  the directory rejected the query
    401  the directory rejected the configured key
    403  the key tier does not allow the call
    404  no such supplier
    429  rate limited by the directory
    502  unexpected status or an unparsable body
    503  not configured
    504  the directory did not answer in time
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import config

log = logging.getLogger("reevol")

# Directory attribution. Profile links always point at the directory itself;
# the label stays generic so no vendor name is surfaced in the UI copy.
SOURCE_NAME = "Supplier directory"
SOURCE_URL = "https://source.reevol.com/"

SUPPLIER_NOTE = (
    "Supplier profiles are directory data — a starting point for due diligence, "
    "not a verified audit, a supplier recommendation or a live quotation."
)

# The directory accepts HS/HSN codes of 2, 4, 6 or 8 digits.
HS_CODE_RE = re.compile(r"^[0-9]{2}(?:[0-9]{2}(?:[0-9]{2}(?:[0-9]{2})?)?)?$")
# Digits plus dot/space separators. Deliberately excludes "-" so a CAS number
# such as 108-65-6 is never mistaken for an HS code.
HS_CANDIDATE_RE = re.compile(r"^[0-9.\s]+$")

# Fields kept from an upstream supplier card. Anything else is dropped so the
# contract with the frontend stays stable when the directory adds fields.
CARD_FIELDS = (
    "id",
    "slug",
    "legalNameEn",
    "legalNameZh",
    "hqCity",
    "hqCountry",
    "industryPrimary",
    "hsCodes",
    "visibilityScore",
    "url",
)

CN_CITY_MAP: dict[str, str] = {
    "西安": "Xi'an", "牡丹江": "Mudanjiang", "北京": "Beijing", "上海": "Shanghai",
    "深圳": "Shenzhen", "广州": "Guangzhou", "天津": "Tianjin", "重庆": "Chongqing",
    "成都": "Chengdu", "武汉": "Wuhan", "杭州": "Hangzhou", "南京": "Nanjing",
    "苏州": "Suzhou", "无锡": "Wuxi", "常州": "Changzhou", "宁波": "Ningbo",
    "温州": "Wenzhou", "金华": "Jinhua", "台州": "Taizhou", "绍兴": "Shaoxing",
    "嘉兴": "Jiaxing", "湖州": "Huzhou", "舟山": "Zhoushan", "衢州": "Quzhou",
    "丽水": "Lishui", "合肥": "Hefei", "芜湖": "Wuhu", "蚌埠": "Bengbu",
    "淮南": "Huainan", "马鞍山": "Ma'anshan", "淮北": "Huaibei", "铜陵": "Tongling",
    "安庆": "Anqing", "黄山": "Huangshan", "滁州": "Chuzhou", "阜阳": "Fuyang",
    "宿州": "Suzhou", "六安": "Lu'an", "亳州": "Bozhou", "池州": "Chizhou",
    "宣城": "Xuancheng", "福州": "Fuzhou", "厦门": "Xiamen", "泉州": "Quanzhou",
    "漳州": "Zhangzhou", "莆田": "Putian", "三明": "Sanming", "南平": "Nanping",
    "龙岩": "Longyan", "宁德": "Ningde", "南昌": "Nanchang", "九江": "Jiujiang",
    "赣州": "Ganzhou", "吉安": "Ji'an", "宜春": "Yichun", "抚州": "Fuzhou",
    "上饶": "Shangrao", "景德镇": "Jingdezhen", "萍乡": "Pingxiang", "新余": "Xinyu",
    "鹰潭": "Yingtan", "济南": "Jinan", "青岛": "Qingdao", "淄博": "Zibo",
    "枣庄": "Zaozhuang", "东营": "Dongying", "烟台": "Yantai", "潍坊": "Weifang",
    "济宁": "Jining", "泰安": "Tai'an", "威海": "Weihai", "日照": "Rizhao",
    "临沂": "Linyi", "德州": "Dezhou", "聊城": "Liaocheng", "滨州": "Binzhou",
    "菏泽": "Heze", "郑州": "Zhengzhou", "开封": "Kaifeng", "洛阳": "Luoyang",
    "平顶山": "Pingdingshan", "安阳": "Anyang", "鹤壁": "Hebi", "新乡": "Xinxiang",
    "焦作": "Jiaozuo", "濮阳": "Puyang", "许昌": "Xuchang", "漯河": "Luohe",
    "三门峡": "Sanmenxia", "南阳": "Nanyang", "商丘": "Shangqiu", "信阳": "Xinyang",
    "周口": "Zhoukou", "驻马店": "Zhumadian", "黄石": "Huangshi", "十堰": "Shiyan",
    "宜昌": "Yichang", "襄阳": "Xiangyang", "鄂州": "Ezhou", "荆门": "Jingmen",
    "孝感": "Xiaogan", "荆州": "Jingzhou", "黄冈": "Huanggang", "咸宁": "Xianning",
    "随州": "Suizhou", "恩施": "Enshi", "长沙": "Changsha", "株洲": "Zhuzhou",
    "湘潭": "Xiangtan", "衡阳": "Hengyang", "邵阳": "Shaoyang", "岳阳": "Yueyang",
    "常德": "Changde", "张家界": "Zhangjiajie", "益阳": "Yiyang", "郴州": "Chenzhou",
    "永州": "Yongzhou", "怀化": "Huaihua", "娄底": "Loudi", "湘西": "Xiangxi",
    "韶关": "Shaoguan", "珠海": "Zhuhai", "汕头": "Shantou", "佛山": "Foshan",
    "江门": "Jiangmen", "湛江": "Zhanjiang", "茂名": "Maoming", "肇庆": "Zhaoqing",
    "惠州": "Huizhou", "梅州": "Meizhou", "汕尾": "Shanwei", "河源": "Heyuan",
    "阳江": "Yangjiang", "清远": "Qingyuan", "东莞": "Dongguan", "中山": "Zhongshan",
    "潮州": "Chaozhou", "揭阳": "Jieyang", "云浮": "Yunfu", "南宁": "Nanning",
    "柳州": "Liuzhou", "桂林": "Guilin", "梧州": "Wuzhou", "北海": "Beihai",
    "防城港": "Fangchenggang", "钦州": "Qinzhou", "贵港": "Guigang", "玉林": "Yulin",
    "百色": "Baise", "贺州": "Hezhou", "河池": "Hechi", "来宾": "Laibin",
    "崇左": "Chongzuo", "海口": "Haikou", "三亚": "Sanya", "三沙": "Sansha",
    "儋州": "Danzhou", "自贡": "Zigong", "攀枝花": "Panzhihua", "泸州": "Luzhou",
    "德阳": "Deyang", "绵阳": "Mianyang", "广元": "Guangyuan", "遂宁": "Suining",
    "内江": "Neijiang", "乐山": "Leshan", "南充": "Nanchong", "眉山": "Meishan",
    "宜宾": "Yibin", "广安": "Guang'an", "达州": "Dazhou", "雅安": "Ya'an",
    "巴中": "Bazhong", "资阳": "Ziyang", "阿坝": "Ngawa", "甘孜": "Garze",
    "凉山": "Liangshan", "贵阳": "Guiyang", "六盘水": "Liupanshui", "遵义": "Zunyi",
    "安顺": "Anshun", "毕节": "Bijie", "铜仁": "Tongren", "黔西南": "Qianxinan",
    "黔东南": "Qiandongnan", "黔南": "Qiannan", "昆明": "Kunming", "曲靖": "Qujing",
    "玉溪": "Yuxi", "保山": "Baoshan", "昭通": "Zhaotong", "丽江": "Lijiang",
    "普洱": "Pu'er", "临沧": "Lincang", "楚雄": "Chuxiong", "红河": "Honghe",
    "文山": "Wenshan", "西双版纳": "Xishuangbanna", "大理": "Dali", "德宏": "Dehong",
    "怒江": "Nujiang", "迪庆": "Diqing", "拉萨": "Lhasa", "日喀则": "Shigatse",
    "昌都": "Chamdo", "林芝": "Nyingchi", "山南": "Shannan", "那曲": "Nagqu",
    "阿里": "Ngari", "铜川": "Tongchuan", "宝鸡": "Baoji", "咸阳": "Xianyang",
    "渭南": "Weinan", "延安": "Yan'an", "汉中": "Hanzhong", "榆林": "Yulin",
    "安康": "Ankang", "商洛": "Shangluo", "兰州": "Lanzhou", "嘉峪关": "Jiayuguan",
    "金昌": "Jinchang", "白银": "Baiyin", "天水": "Tianshui", "武威": "Wuwei",
    "张掖": "Zhangye", "平凉": "Pingliang", "酒泉": "Jiuquan", "庆阳": "Qingyang",
    "定西": "Dingxi", "陇南": "Longnan", "临夏": "Linxia", "甘南": "Gannan",
    "西宁": "Xining", "海东": "Haidong", "海北": "Haibei", "黄南": "Huangnan",
    "海南": "Hainan", "果洛": "Golog", "玉树": "Yushu", "海西": "Haixi",
    "银川": "Yinchuan", "石嘴山": "Shizuishan", "吴忠": "Wuzhong", "固原": "Guyuan",
    "中卫": "Zhongwei", "乌鲁木齐": "Urumqi", "克拉玛依": "Karamay", "吐鲁番": "Turpan",
    "哈密": "Hami", "昌吉": "Changji", "博尔塔拉": "Bortala", "巴音郭楞": "Bayingolin",
    "阿克苏": "Aksu", "克孜勒苏": "Kizilsu", "喀什": "Kashgar", "和田": "Hotan",
    "伊犁": "Ili", "塔城": "Tacheng", "阿勒泰": "Altay", "石河子": "Shihezi",
    "大连": "Dalian", "沈阳": "Shenyang", "鞍山": "Anshan", "抚顺": "Fushun",
    "本溪": "Benxi", "丹东": "Dandong", "锦州": "Jinzhou", "营口": "Yingkou",
    "阜新": "Fuxin", "辽阳": "Liaoyang", "盘锦": "Panjin", "铁岭": "Tieling",
    "朝阳": "Chaoyang", "葫芦岛": "Huludao", "长春": "Changchun", "吉林": "Jilin",
    "四平": "Siping", "辽源": "Liaoyuan", "通化": "Tonghua", "白山": "Baishan",
    "松原": "Songyuan", "白城": "Baicheng", "延边": "Yanbian", "延吉": "Yanji",
    "哈尔滨": "Harbin", "齐齐哈尔": "Qiqihar", "鸡西": "Jixi", "鹤岗": "Hegang",
    "双鸭山": "Shuangyashan", "大庆": "Daqing", "伊春": "Yichun", "佳木斯": "Jiamusi",
    "七台河": "Qitaihe", "黑河": "Heihe", "绥化": "Suihua", "大兴安岭": "Daxing'anling",
    "呼和浩特": "Hohhot", "包头": "Baotou", "乌海": "Wuhai", "赤峰": "Chifeng",
    "通辽": "Tongliao", "鄂尔多斯": "Ordos", "呼伦贝尔": "Hulunbuir", "巴彦淖尔": "Bayannur",
    "乌兰察布": "Ulanqab", "兴安": "Hinggan", "锡林郭勒": "Xilingol", "阿拉善": "Alxa",
    "石家庄": "Shijiazhuang", "唐山": "Tangshan", "秦皇岛": "Qinhuangdao", "邯郸": "Handan",
    "邢台": "Xingtai", "保定": "Baoding", "张家口": "Zhangjiakou", "承德": "Chengde",
    "沧州": "Cangzhou", "廊坊": "Langfang", "衡水": "Hengshui", "太原": "Taiyuan",
    "大同": "Datong", "阳泉": "Yangquan", "长治": "Changzhi", "晋城": "Jincheng",
    "朔州": "Shuozhou", "晋中": "Jinzhong", "运城": "Yuncheng", "忻州": "Xinzhou",
    "临汾": "Linfen", "吕梁": "Lvliang", "香港": "Hong Kong", "澳门": "Macau", "台北": "Taipei"
}


def _to_english_city(city: Any) -> str | None:
    if not city:
        return None
    raw = str(city).strip()
    if not raw:
        return None
    if raw in CN_CITY_MAP:
        return CN_CITY_MAP[raw]
    clean = re.sub(r"(市|省|地区|县|区)$", "", raw)
    if clean in CN_CITY_MAP:
        return CN_CITY_MAP[clean]
    if re.search(r"[\u4e00-\u9fff]", raw):
        return None
    return raw


class ReevolError(Exception):
    """Upstream or configuration failure; carries an HTTP status for routing."""

    def __init__(self, status: int, message: str, kind: str = "upstream"):
        super().__init__(message)
        self.status = status
        self.kind = kind


# --- upstream transport (the only place a key leaves the process) ---------

# Tests monkeypatch this hook: (url, headers, timeout) -> (status, body_bytes).
HttpHook = Callable[[str, dict[str, str], float], tuple[int, bytes]]


def _urllib_http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:  # non-2xx still has a body
        return error.code, error.read()


_http_get: HttpHook = _urllib_http_get

# Throttle + cache state (single process; uvicorn runs one worker per container).
_throttle_lock = threading.Lock()
_last_request_at = 0.0
_response_cache: dict[str, tuple[float, Any]] = {}


def _throttle() -> None:
    """Space upstream calls out to stay inside the documented rate limit."""
    global _last_request_at
    with _throttle_lock:
        wait = config.REEVOL_MIN_REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.monotonic()


def _cache_key(path: str, params: dict[str, Any]) -> str:
    safe = {k: str(v) for k, v in sorted(params.items()) if v not in (None, "")}
    return f"{path}?{urllib.parse.urlencode(safe)}"


def _get_json(path: str, params: dict[str, Any], *, timeout: float | None = None) -> Any:
    """One upstream GET. The key travels in the header and nothing else."""
    url = config.REEVOL_BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    headers = {"accept": "application/json", "user-agent": "OneRadar/1.0"}
    if config.REEVOL_API_KEY:
        headers["authorization"] = f"Bearer {config.REEVOL_API_KEY}"
    limit = timeout if timeout is not None else config.REEVOL_TIMEOUT_SECONDS

    _throttle()
    try:
        status, body = _http_get(url, headers, limit)
    except OSError:
        raise ReevolError(504, "Supplier directory did not respond in time", "timeout") from None

    # The status is logged, never the URL's credentials or the response body.
    if status == 429:
        log.warning("Supplier directory rate limit reached (HTTP 429)")
        raise ReevolError(429, "Supplier directory rate limit reached — try again shortly", "rate_limit")
    if status == 401:
        log.error("Supplier directory rejected the configured key (HTTP 401)")
        raise ReevolError(401, "Supplier directory rejected the configured key", "auth")
    if status == 403:
        raise ReevolError(403, "The configured key tier does not allow this call", "auth")
    if status == 404:
        raise ReevolError(404, "Not found in the supplier directory", "not_found")
    if status >= 500:
        raise ReevolError(502, "Supplier directory is unavailable", "upstream")
    if status >= 400:
        raise ReevolError(400, "Supplier directory rejected this query", "bad_request")
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ReevolError(502, "Supplier directory returned an unreadable response", "bad_response") from None


def _get_json_cached(path: str, params: dict[str, Any], *, bust_cache: bool = False) -> Any:
    """``_get_json`` with an in-process TTL cache keyed on path + params."""
    key = _cache_key(path, params)
    if not bust_cache:
        hit = _response_cache.get(key)
        if hit and time.monotonic() - hit[0] < config.REEVOL_CACHE_TTL_SECONDS:
            return hit[1]
    payload = _get_json(path, params)
    _response_cache[key] = (time.monotonic(), payload)
    return payload


# --- response normalisation ------------------------------------------------


def _cards(payload: Any) -> list[dict[str, Any]]:
    """Keep only the fields the frontend renders; drop anything unusable."""
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return []
    cards: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        card = {field: item.get(field) for field in CARD_FIELDS}
        if not (card.get("legalNameEn") or card.get("slug")):
            continue
        if card.get("hqCity"):
            card["hqCity"] = _to_english_city(card["hqCity"])
        hs = card.get("hsCodes")
        card["hsCodes"] = [str(h) for h in hs] if isinstance(hs, list) else []
        cards.append(card)
    return cards


# --- public entry points ---------------------------------------------------


def classify_query(query: str) -> tuple[str, str | None]:
    """Decide how a search box entry should be looked up.

    Returns ``(mode, value)`` where mode is ``"hs_code"``, ``"name"`` or
    ``"invalid"``. Supports all HS formats: 2, 4, 6, 8, 10 or 12-digit codes,
    dotted (3907.30), spaced, dashed, and prefixed with HS/HSN/Tariff/Code.
    A CAS number such as 108-65-6 stays a name search.
    """
    raw = query.strip()
    if not raw:
        return "name", ""

    # CAS numbers (e.g. 108-65-6) must remain name searches
    if re.match(r"^(?:cas|cas\s*no|cas\s*#)?\s*[:#\-]?\s*\d{2,7}-\d{2}-\d$", raw, re.IGNORECASE):
        return "name", raw

    # Strip prefixes like "HS Code:", "HSN Code:", "HS:", "HSN:", "Tariff:", "HS", "HSN", "Code"
    cleaned = re.sub(r"^(?:hsn\s*code|hs\s*code|hsn|hs|tariff|code)\s*[:#\-]?\s*", "", raw, flags=re.IGNORECASE).strip()

    # If it was prefixed or matches digits with dots/spaces/dashes
    if cleaned and (HS_CANDIDATE_RE.match(cleaned) or (cleaned != raw and re.match(r"^[0-9.\s\-]+$", cleaned))):
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) in (1, 3, 5):
            digits = digits.zfill(len(digits) + 1)
        if HS_CODE_RE.match(digits):
            return "hs_code", digits
        if len(digits) > 8:
            # 10 or 12 digit HTS / national code -> directory supports up to 8 digits
            return "hs_code", digits[:8]
        return "invalid", digits

    # Check for embedded "(HS 390730)" or "HS: 390730" inside product string
    m = re.search(r"\b(?:hs|hsn|tariff|code)\s*[:#\-]?\s*([0-9]{2,10}(?:[.\s\-][0-9]{2,6})*)", raw, re.IGNORECASE)
    if m:
        emb_digits = re.sub(r"\D", "", m.group(1))
        if len(emb_digits) in (1, 3, 5):
            emb_digits = emb_digits.zfill(len(emb_digits) + 1)
        if HS_CODE_RE.match(emb_digits):
            return "hs_code", emb_digits
        if len(emb_digits) > 8:
            return "hs_code", emb_digits[:8]

    return "name", raw


def find_suppliers_by_hs_code(
    hs_code: str,
    *,
    country: str | None = None,
    business_type: str | None = None,
    limit: int = 12,
    bust_cache: bool = False,
) -> list[dict[str, Any]]:
    """Suppliers that manufacture or trade goods under an HS code."""
    clean = re.sub(r"^(?:hsn\s*code|hs\s*code|hsn|hs|tariff|code)\s*[:#\-]?\s*", "", hs_code, flags=re.IGNORECASE).strip()
    digits = re.sub(r"\D", "", clean)
    if len(digits) in (1, 3, 5):
        digits = digits.zfill(len(digits) + 1)
    if len(digits) > 8:
        digits = digits[:8]
    if not HS_CODE_RE.match(digits):
        raise ReevolError(400, "HS code must be 2, 4, 6 or 8 digits", "bad_request")
    payload = _get_json_cached(
        f"/suppliers/by-hs-code/{digits}",
        {"country": country, "businessType": business_type, "limit": limit},
        bust_cache=bust_cache,
    )
    return _cards(payload)


def search_suppliers(query: str, *, limit: int = 12, bust_cache: bool = False) -> list[dict[str, Any]]:
    """Suppliers matching a company name, brand or alias."""
    if len(query.strip()) < 2:
        raise ReevolError(400, "Enter at least 2 characters", "bad_request")
    payload = _get_json_cached(
        "/suppliers/search",
        {"query": query.strip(), "limit": limit},
        bust_cache=bust_cache,
    )
    return _cards(payload)


# --- exact vs related matching ----------------------------------------------


def _hs_norm(value: Any) -> str:
    """Normalize an HS code's accepted separators without changing its digits."""
    return re.sub(r"[.\s]", "", str(value))


def _card_key(card: dict[str, Any]) -> str:
    """Identity used to deduplicate cards across the two upstream lookups."""
    return str(card.get("id") or card.get("slug") or card.get("legalNameEn") or "")


def _has_exact_hs(card: dict[str, Any], hs_code: str) -> bool:
    """True only when the card itself lists the requested code.

    A supplier that merely came back from a broader lookup is not an exact
    match — a non-empty response is never assumed to mean exact matches.
    Exact matches require the same number of digits as the requested code.
    """
    card_codes = {_hs_norm(h) for h in card.get("hsCodes") or []}
    return hs_code in card_codes


def find_suppliers(
    query: str,
    *,
    country: str | None = None,
    business_type: str | None = None,
    limit: int = 12,
    bust_cache: bool = False,
    include_related: bool = False,
) -> dict[str, Any]:
    """Look up suppliers for a search box entry, routing on what it looks like.

    Returns an envelope the router can return as-is::

        {"mode", "query", "hs_code", "heading", "results", "hs6_results",
         "related_results", "match", "note"}

    The entered term is never overwritten: ``query`` keeps it as typed and
    ``hs_code`` the normalised code, with any broader 4-digit heading reported
    separately in ``heading``.

    An HS code is looked up exactly as entered first, and only cards that list
    that code themselves count as ``results`` (``match="exact"``). When a code
    longer than four digits finds nothing — or the caller passes
    ``include_related`` — the 4-digit heading is looked up as well and its
    cards come back in ``related_results`` (``match="related"``), kept out of
    the exact list so the two are never silently mixed.

    An HS code of the wrong length comes back as ``mode="invalid"`` with an
    empty result list and a note explaining the expected length — that is user
    guidance, not a failure, so it is not an error.
    """
    mode, value = classify_query(query)
    if mode == "invalid":
        return {
            "mode": "invalid",
            "query": query.strip(),
            "hs_code": None,
            "heading": None,
            "results": [],
            "hs6_results": [],
            "related_results": [],
            "match": "invalid",
            "note": "An HS code must be 2, 4, 6 or 8 digits. "
            "For a company name, search with at least 2 characters.",
        }
    if mode == "name":
        cards = search_suppliers(value or "", limit=limit, bust_cache=bust_cache)
        return {
            "mode": mode,
            "query": query.strip(),
            "hs_code": None,
            "heading": None,
            "results": cards,
            "hs6_results": [],
            "related_results": [],
            "match": "name" if cards else "none",
            "note": SUPPLIER_NOTE,
        }

    # --- HS code: exact first, the 4-digit heading only as a labelled fallback
    code = value or ""
    cards: list[dict[str, Any]] = []
    queried_six_digit = False
    try:
        cards = find_suppliers_by_hs_code(
            code,
            country=country,
            business_type=business_type,
            limit=limit,
            bust_cache=bust_cache,
        )
    except ReevolError as err:
        if len(code) == 8 and err.status in (400, 404):
            # Upstream might only index up to 6-digit HS codes; fall back to 6-digit
            try:
                cards = find_suppliers_by_hs_code(
                    code[:6],
                    country=country,
                    business_type=business_type,
                    limit=limit,
                    bust_cache=bust_cache,
                )
                queried_six_digit = True
            except ReevolError:
                cards = []
        else:
            raise

    # If 8-digit lookup returned no cards, also check 6-digit subheading
    if len(code) == 8 and not cards:
        try:
            cards = find_suppliers_by_hs_code(
                code[:6],
                country=country,
                business_type=business_type,
                limit=limit,
                bust_cache=bust_cache,
            )
            queried_six_digit = True
        except ReevolError:
            pass

    exact = [card for card in cards if _has_exact_hs(card, code)]
    hs6 = (
        [
            card for card in cards
            if code[:6] in {_hs_norm(h) for h in card.get("hsCodes") or []}
            and not _has_exact_hs(card, code)
        ]
        if len(code) == 8 else []
    )
    # Reevol's 8-digit endpoint can return broad heading results without the
    # HS6-indexed suppliers. Query HS6 separately when no exact 8-digit card
    # or HS6 card was present in that response.
    if len(code) == 8 and not exact and not hs6 and not queried_six_digit:
        try:
            six_cards = find_suppliers_by_hs_code(
                code[:6],
                country=country,
                business_type=business_type,
                limit=limit,
                bust_cache=bust_cache,
            )
            existing = {_card_key(card) for card in cards}
            cards.extend(card for card in six_cards if _card_key(card) not in existing)
            exact = [card for card in cards if _has_exact_hs(card, code)]
            hs6 = [
                card for card in cards
                if code[:6] in {_hs_norm(h) for h in card.get("hsCodes") or []}
                and not _has_exact_hs(card, code)
            ]
        except ReevolError:
            pass
    related: list[dict[str, Any]] = []
    heading = code[:4] if len(code) > 4 else None
    if heading and (not exact or include_related):
        try:
            wider = find_suppliers_by_hs_code(
                heading,
                country=country,
                business_type=business_type,
                limit=limit,
                bust_cache=bust_cache,
            )
        except ReevolError:
            # Widening is enrichment: keep exact results when there are any,
            # and only surface the failure when the heading was the only hope.
            if not exact:
                raise
            wider = []
        seen = {_card_key(card) for card in exact + hs6}
        for card in wider:
            # Reclassify heading results from each card's own codes.
            if _has_exact_hs(card, code) and _card_key(card) not in seen:
                seen.add(_card_key(card))
                exact.append(card)
            elif len(code) == 8 and code[:6] in {_hs_norm(h) for h in card.get("hsCodes") or []} and _card_key(card) not in seen:
                seen.add(_card_key(card))
                hs6.append(card)
        if include_related or not exact:
            for card in wider:
                codes = {_hs_norm(h) for h in card.get("hsCodes") or []}
                if _has_exact_hs(card, code) or (len(code) == 8 and code[:6] in codes):
                    continue
                if _card_key(card) in seen:
                    continue
                seen.add(_card_key(card))
                related.append(card)
    return {
        "mode": mode,
        "query": query.strip(),
        "hs_code": code,
        "heading": heading,
        "results": exact,
        "hs6_results": hs6,
        "related_results": related,
        "match": "exact" if exact else ("hs6" if hs6 else ("related" if related else "none")),
        "note": SUPPLIER_NOTE,
    }
