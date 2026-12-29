"""Collect link cards only. Keep the last good archive during feed outages."""
import json
import re
import time
from datetime import datetime
from html.parser import HTMLParser
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

FEEDS = {
    "Business Insurance": "https://www.businessinsurance.com/feed/",
    "Carrier Management": "https://www.carriermanagement.com/feed/",
    "Insurance Asia": "https://insuranceasia.com/rss.xml",
    "Reinsurance News": "https://www.reinsurancene.ws/feed/",
    "Artemis": "https://www.artemis.bm/feed/",
    "Insurance Journal": "https://www.insurancejournal.com/rss/news/international/",
}
ARCHIVE = Path("news.json")


def parse(xml, source):
    host = urlsplit(FEEDS[source]).hostname
    for item in ElementTree.fromstring(xml).iter("item"):
        try:
            title = " ".join(unescape(item.findtext("title") or "").split())
            link = urlsplit(item.findtext("link") or "")
            date = int(parsedate_to_datetime(item.findtext("pubDate")).timestamp())
            if not title or link.scheme != "https" or link.netloc != host:
                continue
            body = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or item.findtext("description") or ""
            image = re.search(r'<img\b[^>]*?\ssrc="(https://[^"]+)"', body, re.I)
            img = unescape(image[1]) if image else ""
            if urlsplit(img).hostname != host:
                img = ""
            summary = unescape(re.sub(r"<[^>]*>", " ", item.findtext("description") or ""))[:800]
            yield dict(**analysis_flags(title, summary), title=title[:350], url=link._replace(query="", fragment="").geturl(),
                       date=date, source=source, img=img)
        except (TypeError, ValueError, OverflowError):
            continue


VN = "Tài chính Bảo hiểm"
VN_SITE = "https://taichinhbaohiem.vn/"


def download(url, timeout=25):
    request = Request(url, headers={"User-Agent": "InsuranceMastery/1.0 RSS reader"})
    with urlopen(request, timeout=timeout) as response:
        return response.read(8_000_000)


# The category page also contains unrelated site-wide highlights.
INSURANCE_TOPIC = re.compile(
    r"bảo hiểm|nhân thọ|bồi thường|tính toán|bancassurance|insurtech|bảo việt|"
    r"life|hanoi re|pvi|opes|prudential|generali|aia|chubb|fwd|bảo minh",
    re.IGNORECASE,
)


class InsuranceLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.titles = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        data = dict(attrs)
        url = data.get("href") or ""
        title = " ".join((data.get("title") or "").split())
        if url.startswith(VN_SITE) and url.endswith(".html") and INSURANCE_TOPIC.search(title):
            self.titles[url] = title[:350]


def vietnamese_news(category, sitemap):
    # The general feed can lag behind the insurance section by several weeks.
    links = InsuranceLinks()
    links.feed(category.decode("utf-8"))
    for item in ElementTree.fromstring(sitemap):
        url = item.findtext("{*}loc")
        if url not in links.titles:
            continue
        try:
            date = int(datetime.fromisoformat(item.findtext("{*}lastmod")).timestamp())
        except (ValueError, TypeError, OverflowError):
            continue
        img = item.findtext("{*}image/{*}loc") or ""
        if not img.startswith("https://t.ex-cdn.com/taichinhbaohiem.vn/"):
            img = ""
        yield dict(title=links.titles[url], url=url, source=VN, date=date, img=img)


VIETNAM = re.compile(r"\b(viet ?nam(ese)?|hanoi|ho chi minh)\b", re.I)
ASIA = re.compile(
    r"\b(asia[n]?|apac|asean|south[- ]east asia|singapore|malaysia|indonesia|thailand|thai|"
    r"philippine|filipino|laos|cambodia|myanmar|brunei|china|chinese|hong kong|macau|"
    r"taiwan|japan|korea|india|pakistan|bangladesh|sri lanka|nepal|mongolia|"
    r"uae|saudi arabia|dubai|qatar|kazakhstan)(s|ese|n|ns|an|ans)?\b", re.I)
PROMOTION = re.compile(
    r"vinh danh|kỷ niệm|giải thưởng|top \d+|khám miễn phí|podcast|ký thỏa thuận|"
    r"ký kết|mở rộng giá trị|hành trình|ra mắt tạp chí|awards?|appoints?|named ceo|sponsored|event-news", re.I)
TOPIC = re.compile(
    r"insur|underwrit|premiums?|claims?|policyholders?|actuar|solvency|cat bonds?|"
    r"catastrophe bonds?|bancassurance|protection gap|loss ratio|health cover|insured losses|reinsurance", re.I)


# Follow dedicated company feeds, but never infer authorship from a tag.
COMPANIES = ("Swiss Re", "Munich Re", "Hannover Re", "SCOR", "Aon", "Marsh",
             "WTW", "Guy Carpenter", "Gallagher Re", "Howden")
MARKET = re.compile(
    r"\b(reinsurance|reinsurers?|insurers?|insurance|premiums?|renewals?|underwriting|"
    r"insured losses|claims|loss ratios?|combined ratios?|property cat|cat pricing|"
    r"cat bonds?|parametric|pension risk transfer|ils|risk transfer|cover|capacity|nat cat)\b", re.I)
SIGNAL = re.compile(
    r"outlook|forecast|predict|expect|projected|estimate|survey|poll finds|warns|"
    r"trends?|pressures?|soften|harden|pricing|price reductions?|rate[s]? (?:cut|declin|ris)|"
    r"renewals?|premium growth|profitability|demand|sees |could |set to |"
    r"to (?:reach|rise|fall|grow|shape|drive)|insured losses|claims .*increase|viewpoint", re.I)
NOISE = re.compile(
    r"defeats suit|forecasting bill|appoint|hire[sd]|names |named |leadership|launch|sponsor|acqui[rs]|sues|lawsuit|dispute|"
    r"partnership|deal closes|net income|revenue|financial targets|profit target|people moves|"
    r"secures|debut|cyber attacks? will not impact|\bCEO\b", re.I)


def analysis_flags(title, summary):
    if NOISE.search(title) or not SIGNAL.search(title):
        return {}
    if not MARKET.search(title) and not (
        re.search(r"rates|capital|costs|risk|losses|market", title, re.I) and MARKET.search(summary)
    ):
        return {}
    flags = {"analysis": True}
    # Record mentions only. Neither tag membership nor a mention proves endorsement.
    for name in COMPANIES:
        if re.search(r"\b" + re.escape(name) + r"\b", title + " " + summary, re.I):
            flags["company"] = name
            break
    return flags


NEU = "https://khoabaohiem.neu.edu.vn"
FACULTY = "Khoa Bảo hiểm NEU"

def neu_page(path):
    url = NEU + path
    data = download(url, 9)
    cookie = re.search(rb'document.cookie="(D1N=[a-fA-F0-9]+)"', data[:500])
    if cookie:
        req = Request(url, headers={"Cookie": cookie[1].decode(), "User-Agent":"InsuranceMastery/1.0 RSS reader"})
        with urlopen(req, timeout=9) as res:
            data = res.read(3000000)
    return data.decode("utf8", "replace")


def neu_rows(page, jobs, now):
    from datetime import timezone, timedelta
    tz = timezone(timedelta(hours=7))
    category = 'viec-lam-1797' if jobs else 'sinh-vien-1078'
    for block in page.split('class="article-thumb"')[1:]:
        link = re.search(r'<h3[^>]*>\s*<a href="(/vi/'+category+r'/[\w%-]+)">(.*?)</a>',block,re.S)
        date = re.search(r'(\d+) tháng (\d+), (\d{4})',block)
        if not link or not date:
            continue
        d,m,y = map(int,date.groups())
        posted = int(datetime(y,m,d,tzinfo=tz).timestamp())
        if not now-30*86400 <= posted <= now:
            continue
        title = unescape(re.sub('<[^>]+>', '',link[2])).strip()
        row = dict(title=title,date=posted,source=FACULTY,url=NEU+link[1])
        img = re.search(r'src="(/Temp/ArticleImage/[^"]+)"',block)
        if img:
            row['img']=NEU+img[1]
        if jobs:
            row.update(job=True,expires=posted+14*86400)
            text = title
            try:
                content = neu_page(link[1]).split('class="chitietbaiviet"')[-1].split('class="noidungxem"')[0].split('clear: both')[0][:8000]
                text += ' '+unescape(re.sub('<[^>]+>', ' ',content))
                end = re.search(r'(?:hạn (?:nộp|nhận)|hạn cuối|ứng tuyển đến)[^\d]{0,42}(\d{1,2})[./-](\d{1,2})[./-](20\d\d)',text,re.I)
                if end:
                    dd,mm,yy=map(int,end.groups())
                    row.update(deadline=True,expires=int(datetime(yy,mm,dd,tzinfo=tz).timestamp())+86400)
            except Exception as e:
                print("NEU detail",e)
            for city,pattern in [('Hà Nội','Hà Nội'),('TP.HCM',r'Hồ Chí Minh|HCM|Sài Gòn'),('Đà Nẵng','Đà Nẵng')]:
                if re.search(pattern,text,re.I):
                    row['city']=city
                    break
        elif re.search('triển vọng|phân tích|nhận định|dự báo|xu hướng',title,re.I):
            row['analysis']=True
        yield row

def region(row):
    if row["source"] == FACULTY:
        return "vn"
    title = row["title"]
    slug = urlsplit(row["url"]).path.rstrip("/").split("/")[-1].replace("-", " ")
    if PROMOTION.search(title) or re.search(r"approve reinsurance partnership|finalises reinsurance transactions", title, re.I) or "/event-news/" in row["url"]:
        return None
    if row["source"] == VN:
        return "vn" if INSURANCE_TOPIC.search(title) else None
    text = title + " " + slug
    if not row.get("analysis") and not TOPIC.search(text):
        return None
    if VIETNAM.search(text):
        return "vn"
    if ASIA.search(text):
        return "asia"
    if row.get("analysis"):
        return "global"
    return None


class CardMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            data = dict(attrs)
            self.meta[data.get("property")] = data.get("content") or ""


def asia_cards(rows, old, now):
    # RSS titles here are standfirsts. Use the publisher's actual headlines.
    known = {r["url"]: r for r in old if r.get("region")}
    candidates = sorted(merge(rows, now), key=lambda r: r["region"] != "vn")
    for row in candidates[:12]:
        if row["url"] in known:
            yield known[row["url"]]
            continue
        try:
            card = CardMetadata()
            card.feed(download(row["url"], timeout=6).decode("utf-8"))
            title = card.meta.get("og:title", "").strip()
            img = card.meta.get("og:image", "")
            if title:
                yield dict(row, title=title[:350], img=img if img.startswith("https://www.cmgassets.com/") else "")
        except Exception as error:
            print("Insurance Asia metadata:", error)


def merge(rows, now):
    unique, urls, titles = [], set(), set()
    for row in sorted(rows, key=lambda x: -x["date"]):
        if row.get("job") and row.get("expires",0)<=now:
            continue
        area = region(row)
        if not area:
            continue
        key = (bool(row.get("job")),re.sub(r"[\W_]+","",row["title"].casefold()))
        if now - 30*86400 <= row["date"] <= now and key not in titles and row["url"] not in urls:
            unique.append(dict(row, region=area))
            titles.add(key)
            urls.add(row["url"])
    return unique


if __name__ == "__main__":
    now = time.time()
    old = json.loads(ARCHIVE.read_text()) if ARCHIVE.exists() else []
    fresh = []
    for path,jobs in [("/vi/sinh-vien-1078",False),("/vi/viec-lam-1797",True)]:
        try:
            fresh.extend(neu_rows(neu_page(path),jobs,now))
        except Exception as error:
            print(FACULTY,error)
    feeds = list(FEEDS.items()) + [
        ("Reinsurance News", "https://www.reinsurancene.ws/tag/" +
         name.lower().replace(" ", "-") + "/feed/") for name in COMPANIES
    ]
    for source, url in feeds:
        try:
            rows = list(parse(download(url, timeout=7), source))
            if source == "Insurance Asia":
                rows = list(asia_cards(rows, old, now))
            print(url, len(merge(rows, now)))
            fresh.extend(rows)
        except Exception as error:
            print(source, error)
    try:
        rows = list(vietnamese_news(download(VN_SITE + "bao-hiem/"), download(VN_SITE + "sitemap.xml")))
        print(VN, len(merge(rows, now)))
        fresh.extend(rows)
    except Exception as error:
        print(VN, error)
    if not merge(fresh, now):
        raise SystemExit("No recent feed entries. Keeping previous archive.")
    result = merge(fresh + old, now)
    ARCHIVE.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Archive:", len(result))
