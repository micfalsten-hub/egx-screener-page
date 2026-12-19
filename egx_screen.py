# -*- coding: utf-8 -*-
"""فلتر الأسهم المصرية — النسخة العامة (كل السوق) + الحالة (٦ شروط).

نسخة عامة من أداة البحث: بتجيب كل الأسهم المقيدة في البورصة المصرية من صفحة
فلتر الأسهم المصرية بتاعة TradingView، بتحسب الخمس أسئلة لكل سهم، وبتطلع
صفحة HTML واحدة (index.html) فيها جدول السوق كله.

مفيش في النسخة دي أي بيانات شخصية: مفيش قائمة متابعة، مفيش أسعار دخول، مفيش
تنبيهات، ومفيش أي ملف محلي بيتقرأ. المصدر الوحيد للبيانات هو الشبكة.

بايثون القياسي بس (standard library) — مفيش أي مكتبة برّه.
"""
import argparse, io, json, os, statistics, sys, time, datetime, urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SCAN_URL = "https://scanner.tradingview.com/egypt/scan"
UA = "Mozilla/5.0 (compatible; egx-screener/1.0; +https://github.com/)"

COLS = ["name", "description", "close", "change", "Perf.1M", "Perf.3M",
        "volume", "average_volume_10d_calc", "relative_volume_10d_calc",
        "sector", "market_cap_basic", "price_earnings_ttm",
        "earnings_per_share_diluted_ttm", "net_income_ttm", "total_revenue_ttm",
        "earnings_per_share_diluted_yoy_growth_ttm", "net_income_yoy_growth_ttm",
        "total_revenue_yoy_growth_ttm",
        "net_income_fq", "total_revenue_fq", "earnings_per_share_diluted_fq",
        "net_income_yoy_growth_fq", "total_revenue_yoy_growth_fq",
        "earnings_per_share_diluted_yoy_growth_fq",
        "return_on_equity", "price_book_ratio", "currency", "update_time",
        "price_52_week_high", "price_52_week_low", "SMA20", "High.5D"]

MIN_ROWS = 50              # أقل عدد أسهم مقبول من المصدر
MIXED_SECTORS = {"Finance", "Miscellaneous"}
LIQ_HIGH = 10_000_000.0     # جنيه في اليوم — خروج سهل
LIQ_LOW = 2_000_000.0       # أقل من كده خروج صعب
REL_HOT = 1.0               # حجم تداول = متوسط ١٠ أيام أو أكتر

# ---- قواعد عمود الحالة (الشروط الستة) — كل رقم هنا ظاهر في الصفحة وفي README
DROP_3M = -20.0             # الشرط ٣: نزل ٢٠٪ أو أكتر في ٣ شهور
NEAR_LOW = 1.10             # الشرط ٤: جوه ١٠٪ من أدنى ٥٢ أسبوع
NEW_LOW = 1.001             # كسر حزام الأدنى: السعر عند/تحت أدنى ٥٢ أسبوع
MIN_TURNOVER = 20_000_000.0 # الشرط ٥: قيمة تداول يومية ٢٠ مليون جنيه أو أكتر
VOL_HOT = 1.0               # الشرط ٦: الحجم فوق متوسط ١٠ أيام

ST_READY, ST_CAND, ST_FALL, ST_UNK2, ST_OUT = "ready", "candidate", "falling", "unknown", "out"
STATE_LABEL = {ST_READY: "جاهز", ST_CAND: "مرشح", ST_FALL: "لسه نازل",
               ST_UNK2: "مش معروف", ST_OUT: "مش في الشرط"}
STATE_MARK = {ST_READY: "✔", ST_CAND: "◐", ST_FALL: "↓", ST_UNK2: "؟", ST_OUT: "·"}
STATE_RANK = {ST_READY: 4, ST_CAND: 3, ST_FALL: 2, ST_UNK2: 1, ST_OUT: 0}

RULE_TEXT = ("جاهز = س٢ أخضر + س٣ أخضر + نزل ٢٠٪+ في ٣ شهور + جوه ١٠٪ من أدنى ٥٢ أسبوع + "
             "تداول يومي ٢٠ مليون جنيه أو أكتر + التقاطع (إغلاق فوق متوسط ٢٠ يوم أو فوق أعلى ٥ جلسات، "
             "والحجم فوق متوسط ١٠ أيام). كل الشروط الستة بتتحسب من بيانات المصدر، ومفيش أي إدخال يدوي في الأداة.")

ST_PASS, ST_FAIL, ST_UNK, ST_MAN = "pass", "fail", "unknown", "manual"
ST_LABEL = {ST_PASS: "نجح", ST_FAIL: "فشل", ST_UNK: "مش معروف"}
ST_MARK = {ST_PASS: "✔", ST_FAIL: "✘", ST_UNK: "؟"}
BASIS_LABEL = {"data": "الأساس: بيانات المصدر", "weak": "الأساس: مش سليم"}

Q_TITLES = ["س١: الشركة بتعمل إيه وبتربح منين؟",
            "س٢: الأرقام بتحسن ولا بتسوأ؟",
            "س٣: السعر غالي ولا رخيص؟",
            "س٤: فيه سبب دلوقتي؟",
            "س٥: إيه اللي هيخليني أبيع؟"]

Q_SHORT = ["س١", "س٢", "س٣", "س٤", "س٥"]


# ---------------------------------------------------------------- مساعدات

def now_local():
    return datetime.datetime.now()


def num(v):
    try:
        if v is None or v == "":
            return None
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return f
    except Exception:
        return None


def median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def egp(v):
    """مبلغ بالمليون جنيه"""
    if v is None:
        return "—"
    if abs(v) >= 1_000_000_000:
        return "%.1f مليار" % (v / 1_000_000_000)
    return "%.1f مليون" % (v / 1_000_000)


def pct(v):
    return "—" if v is None else "%+.1f%%" % v


# ---------------------------------------------------------------- السحب

def fetch_universe(timeout=30, retries=3, backoff=6):
    """بيسحب كل أسهم EGX. بيرفع استثناء لو فشل أو رجّع عدد قليل — عشان مايتكتبش صفحة ناقصة."""
    payload = {"filter": [{"left": "type", "operation": "equal", "right": "stock"}],
               "options": {"lang": "en"}, "markets": ["egypt"],
               "columns": COLS, "sort": {"sortBy": "name", "sortOrder": "asc"},
               "range": [0, 1000]}
    body = json.dumps(payload).encode("utf-8")
    last = None
    for attempt in range(1, max(1, retries) + 1):
        try:
            req = urllib.request.Request(SCAN_URL, data=body,
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = json.loads(r.read().decode("utf-8"))
            rows = {}
            for item in raw.get("data", []):
                sym = item["s"].split(":")[-1].strip().upper()
                rows[sym] = dict(zip(COLS, item["d"]))
            if len(rows) < MIN_ROWS:
                raise RuntimeError("المصدر رجّع %d سهم بس (أقل من %d)" % (len(rows), MIN_ROWS))
            return rows
        except Exception as e:
            last = e
            print("محاولة %d/%d فشلت: %s" % (attempt, retries, e), file=sys.stderr)
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise RuntimeError("السحب فشل بعد %d محاولات: %s" % (retries, last))


def load_snapshot(path):
    """يقرا لقطة بيانات محفوظة (سطور السكانر زي ما هي) للتجربة أو التوليد من غير نت."""
    with io.open(path, encoding="utf-8") as f:
        blob = json.load(f)
    rows = blob.get("rows") if isinstance(blob, dict) and "rows" in blob else blob
    if not isinstance(rows, dict) or len(rows) < MIN_ROWS:
        raise RuntimeError("اللقطة %s مفيهاش بيانات كفاية" % path)
    return rows


def data_date_of(universe):
    ts = [num(r.get("update_time")) for r in universe.values()]
    ts = [t for t in ts if t and t > 1000000000]
    if not ts:
        return "غير معروف"
    d = datetime.datetime.fromtimestamp(max(ts))
    ar = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
    return "%s (%s)" % (d.strftime("%Y-%m-%d"), ar[d.weekday()])



# ---------------------------------------------------------------- الخمس أسئلة

def q1_business(rec):
    """الشركة بتعمل إيه وبتربح منين؟ — البديل الآلي: صافي ربح الشركة"""
    desc = (rec.get("description") or "").strip()
    sec = (rec.get("sector") or "").strip()
    ni = num(rec.get("net_income_ttm"))
    period = "آخر ١٢ شهر"
    if ni is None:
        ni = num(rec.get("net_income_fq"))
        period = "آخر ربع"
    rev = num(rec.get("total_revenue_ttm"))
    about = []
    if desc:
        about.append("وصف المصدر: %s." % desc)
    if sec:
        about.append("القطاع عند المصدر: %s." % sec)
    about_txt = " ".join(about)
    if ni is None:
        return {"s": ST_UNK, "b": "data",
                "x": ("المصدر مش ناشر صافي ربح للسهم ده، فمش عارفين الشركة بتكسب ولا بتخسر. "
                      + about_txt).strip()}
    if ni > 0:
        extra = ("، وإيرادات آخر ١٢ شهر %s جنيه." % egp(rev)) if rev is not None else "."
        return {"s": ST_PASS, "b": "data",
                "x": ("بتكسب: صافي ربح %s %s جنيه%s %s" % (period, egp(ni), extra, about_txt)).strip()}
    return {"s": ST_FAIL, "b": "data",
            "x": ("بتخسر: صافي ربح %s %s جنيه. %s" % (period, egp(ni), about_txt)).strip()}


def q2_earnings(rec):
    """الأرقام بتحسن ولا بتسوأ؟ — آخر ربع مقابل نفس الربع من السنة اللي فاتت"""
    eps_q = num(rec.get("earnings_per_share_diluted_yoy_growth_fq"))
    ni_q = num(rec.get("net_income_yoy_growth_fq"))
    basis = "ربع سنة (آخر ربع مقابل نفس الربع السنة اللي فاتت)"
    if eps_q is None or ni_q is None:
        eps_q2 = num(rec.get("earnings_per_share_diluted_yoy_growth_ttm"))
        ni_q2 = num(rec.get("net_income_yoy_growth_ttm"))
        if eps_q2 is not None and ni_q2 is not None:
            eps_q, ni_q = eps_q2, ni_q2
            basis = "آخر ١٢ شهر (المصدر مش ناشر أرقام فصلية للسهم ده)"
    if eps_q is None or ni_q is None:
        miss = []
        if eps_q is None:
            miss.append("نمو ربح السهم")
        if ni_q is None:
            miss.append("نمو صافي الربح")
        return {"s": ST_UNK, "b": "data",
                "x": "المصدر مش ناشر " + " و".join(miss) + "، فمفيش مقارنة."}
    txt = "نمو ربح السهم %s وصافي الربح %s — الأساس: %s." % (pct(eps_q), pct(ni_q), basis)
    if (eps_q > 0) != (ni_q > 0):
        return {"s": ST_FAIL, "b": "weak",
                "x": txt + " إشارتين متضادتين: غالبًا عدد الأسهم اتغير (إصدار أو دمج أو تجزئة)، "
                           "فالمقارنة مش على أساس واحد."}
    if abs(eps_q - ni_q) > 20:
        return {"s": ST_UNK, "b": "weak",
                "x": txt + " الفرق بين الرقمين أكبر من ٢٠ نقطة: عدد الأسهم اتحرك، "
                           "فالأرقام على أساسين مختلفين."}
    if eps_q > 0 and ni_q > 0:
        return {"s": ST_PASS, "b": "data", "x": txt + " الاتنين طالعين."}
    return {"s": ST_FAIL, "b": "data", "x": txt + " الاتنين نازلين."}


def q3_valuation(rec, universe):
    """السعر غالي ولا رخيص؟ — مكرر الربحية مقابل وسيط القطاع"""
    pe = num(rec.get("price_earnings_ttm"))
    if pe is None or pe <= 0:
        return {"s": ST_UNK, "b": "data",
                "x": "المصدر مش ناشر مكرر ربحية صالح للسهم ده (غالبًا لأن الشركة خسرانة)."}
    sec = (rec.get("sector") or "").strip()
    if sec in MIXED_SECTORS:
        return {"s": ST_UNK, "b": "weak",
                "x": 'القطاع عند المصدر اسمه "%s" وهو قطاع مختلط (بنوك + عقارات + هولدنج)، '
                     "فوسيطه مش مقارنة عادلة. مكرر الربحية %.1f." % (sec, pe)}
    same = [num(r.get("price_earnings_ttm")) for s, r in universe.items()
            if (r.get("sector") or "") == sec and (num(r.get("price_earnings_ttm")) or 0) > 0]
    if len(same) >= 3:
        med = median(same)
        label = "وسيط قطاع %s (%d شركات)" % (sec, len(same))
        head = "مكرر الربحية %.1f مقابل %s = %.1f. " % (pe, label, med)
        if pe <= med:
            return {"s": ST_PASS, "b": "data", "x": head + "أرخص من القطاع."}
        return {"s": ST_FAIL, "b": "data", "x": head + "أغلى من القطاع."}
    return {"s": ST_UNK, "b": "weak",
            "x": 'قطاع "%s" فيه %d شركة بمكرر ربحية، مش كفاية لحساب وسيط. مكرر السهم %.1f.'
                 % (sec or "غير محدد", len(same), pe)}


def q4_catalyst(rec):
    """فيه سبب دلوقتي؟ — البديل الآلي من حركة السعر والحجم"""
    m1 = num(rec.get("Perf.1M"))
    rv = num(rec.get("relative_volume_10d_calc"))
    ch = num(rec.get("change"))
    bits = []
    if m1 is not None:
        bits.append("السعر في الشهر %s" % pct(m1))
    if ch is not None:
        bits.append("النهاردة %s" % pct(ch))
    if rv is not None:
        bits.append("حجم التداول %.2f مرة متوسط آخر ١٠ أيام" % rv)
    facts = ("الأرقام: " + " · ".join(bits) + ".") if bits else "مفيش بيانات حركة للسهم ده."
    if m1 is None:
        return {"s": ST_UNK, "b": "data", "x": "مفيش بيانات تغير سعر للسهم ده. " + facts}
    if m1 > 0 and (rv is None or rv >= REL_HOT):
        return {"s": ST_PASS, "b": "data",
                "x": "فيه حركة شراء: السعر طالع %s في الشهر وحجم التداول مش ضعيف. %s" % (pct(m1), facts)}
    if m1 <= -3:
        return {"s": ST_FAIL, "b": "data",
                "x": "السعر نازل %s في الشهر، فمفيش سبب ظاهر للدخول دلوقتي. %s" % (pct(m1), facts)}
    return {"s": ST_UNK, "b": "data",
            "x": "السعر شبه واقف في الشهر (%s) ومفيش حجم تداول غير عادي، فمفيش سبب واضح. %s"
                 % (pct(m1), facts)}


def q5_exit(rec, close):
    """إيه اللي هيخليني أبيع؟ — البديل الآلي: السهم سهل الخروج منه؟"""
    liq = (close * num(rec.get("volume"))) if (close and num(rec.get("volume"))) else None
    if liq is None:
        return {"s": ST_UNK, "b": "data",
                "x": "المصدر مش ناشر كمية تداول، فمش عارفين السهم سهل الخروج منه ولا لأ."}
    auto = "قيمة التداول اليومية %s جنيه." % egp(liq)
    if liq >= LIQ_HIGH:
        return {"s": ST_PASS, "b": "data",
                "x": "السهم سهل الخروج منه — %s يعني فيه مشترين كفاية لو حبيت تبيع." % auto}
    if liq < LIQ_LOW:
        return {"s": ST_FAIL, "b": "data",
                "x": "السيولة ضعيفة — %s يعني لو حبيت تبيع ممكن تستنى أو تبيع بسعر أقل." % auto}
    return {"s": ST_UNK, "b": "data",
            "x": "السيولة في النص — %s مش واضح إن الخروج سهل ولا صعب." % auto}



# ---------------------------------------------------------------- الحالة: الشروط الستة

def classify(rec, q2, q3, close, liq):
    """يحدد عمود الحالة من ست شروط، ويرجّع كمان شرح كل شرط بالأرقام.

    ترتيب الحكم (أول شرط مش متحقق هو اللي بيحدد الحالة) موثّق في README.
    """
    lo = num(rec.get("price_52_week_low"))
    m3 = num(rec.get("Perf.3M"))
    sma = num(rec.get("SMA20"))
    h5 = num(rec.get("High.5D"))
    av = num(rec.get("average_volume_10d_calc"))
    vol = num(rec.get("volume"))
    rv = num(rec.get("relative_volume_10d_calc"))

    # ---- الشروط الآلية
    drop_ok = None if m3 is None else (m3 <= DROP_3M)
    near_ok = None if (close is None or not lo or lo <= 0) else (close <= lo * NEAR_LOW)
    liq_ok = None if liq is None else (liq >= MIN_TURNOVER)
    q2s = q2.get("s")
    q3s = q3.get("s")
    q2_ok = True if q2s == ST_PASS else (False if q2s == ST_FAIL else None)
    q3_ok = True if q3s == ST_PASS else (False if q3s == ST_FAIL else None)

    # ---- الشرط ٦: التقاطع
    above20 = None if (sma is None or close is None) else (close > sma)
    above5 = None if (h5 is None or close is None) else (close > h5)
    if above20 is None and above5 is None:
        price_turn = None
    else:
        price_turn = bool(above20) or bool(above5)
    if rv is not None:
        vol_hot = rv > VOL_HOT
    elif vol is not None and av is not None:
        vol_hot = vol > av
    else:
        vol_hot = None
    if price_turn is False:
        turn = False
    elif price_turn is True and vol_hot is True:
        turn = True
    elif price_turn is True and vol_hot is False:
        turn = False
    else:
        turn = None

    # ---- شرح كل شرط بالأرقام (بيظهر في نافذة الحالة)
    if m3 is None:
        c3 = {"t": "نزل ٢٠٪ أو أكتر في ٣ شهور", "s": ST_UNK, "v": "مفيش بيانات تغير ٣ شهور."}
    else:
        c3 = {"t": "نزل ٢٠٪ أو أكتر في ٣ شهور", "s": ST_PASS if drop_ok else ST_FAIL,
              "v": "التغير في ٣ شهور %s — الشرط ٢٠٪- أو أقل." % pct(m3)}
    if close is None or not lo:
        c4 = {"t": "جوه ١٠٪ من أدنى سعر في ٥٢ أسبوع", "s": ST_UNK, "v": "مفيش سعر أو مفيش أدنى ٥٢ أسبوع."}
    else:
        c4 = {"t": "جوه ١٠٪ من أدنى سعر في ٥٢ أسبوع", "s": ST_PASS if near_ok else ST_FAIL,
              "v": "السعر %.2f وأدنى ٥٢ أسبوع %.2f → %s فوق الأدنى (الشرط +10%% أو أقل)."
                   % (close, lo, pct((close / lo - 1) * 100))}
    if liq is None:
        c5 = {"t": "تداول يومي ٢٠ مليون جنيه أو أكتر", "s": ST_UNK, "v": "مفيش كمية تداول."}
    else:
        c5 = {"t": "تداول يومي ٢٠ مليون جنيه أو أكتر", "s": ST_PASS if liq_ok else ST_FAIL,
              "v": "قيمة التداول %s جنيه (السعر × الكمية)." % egp(liq)}
    tbits = []
    if sma is not None:
        tbits.append("متوسط ٢٠ يوم %.2f" % sma)
    if h5 is not None:
        tbits.append("أعلى هاي آخر ٥ جلسات %.2f" % h5)
    if rv is not None:
        tbits.append("الحجم %.2f مرة متوسط ١٠ أيام" % rv)
    elif vol is not None and av is not None:
        tbits.append("الحجم %.0f مقابل متوسط ١٠ أيام %.0f" % (vol, av))
    c6 = {"t": "التقاطع — السهم بدأ يلف", "s": ST_PASS if turn else (ST_UNK if turn is None else ST_FAIL),
          "v": ("السعر %.2f · " % close if close is not None else "") + " · ".join(tbits)
               + ". الشرط: فوق المتوسط أو فوق أعلى ٥ جلسات، والحجم فوق المتوسط."}

    conds = [
        {"t": "س٢ أخضر — الأرقام بتحسن", "s": q2s if q2s in (ST_PASS, ST_FAIL) else ST_UNK, "v": q2.get("x", "")},
        {"t": "س٣ أخضر — أرخص من وسيط القطاع", "s": q3s if q3s in (ST_PASS, ST_FAIL) else ST_UNK, "v": q3.get("x", "")},
        c3, c4, c5, c6,
    ]

    # ---- الحكم
    gate = bool(drop_ok and near_ok and liq_ok)   # بوابات السعر والسيولة عدّت
    if close is None:
        k, why = ST_UNK2, "مش معروف: مفيش سعر للسهم في المصدر."
    elif drop_ok is None:
        k, why = ST_UNK2, "مش معروف: مفيش تغير ٣ شهور."
    elif not drop_ok:
        k, why = ST_OUT, "مش في الشرط: نزل %s في ٣ شهور بس (المطلوب ٢٠٪- أو أقل)." % pct(m3)
    elif near_ok is None:
        k, why = ST_UNK2, "مش معروف: مفيش أدنى ٥٢ أسبوع."
    elif not near_ok:
        k, why = ST_OUT, "مش في الشرط: بعيد عن أدنى ٥٢ أسبوع بـ %s (المطلوب جوه ١٠٪)." % pct((close / lo - 1) * 100)
    elif liq_ok is None:
        k, why = ST_UNK2, "مش معروف: مفيش كمية تداول."
    elif not liq_ok:
        k, why = ST_OUT, "مش في الشرط: تداول %s جنيه بس (المطلوب ٢٠ مليون)." % egp(liq)
    elif q2_ok is None:
        k, why = ST_UNK2, "مش معروف: س٢ مش معروف — مفيش أرقام فصلية كفاية."
    elif q3_ok is None:
        k, why = ST_UNK2, "مش معروف: س٣ مش معروف — مفيش مكرر ربحية أو مفيش وسيط قطاع."
    elif not q2_ok:
        k, why = ST_OUT, "مش في الشرط: س٢ أحمر — الأرباح مش بتتحسن."
    elif not q3_ok:
        k, why = ST_OUT, "مش في الشرط: س٣ أحمر — أغلى من وسيط القطاع."
    elif close is not None and lo and close <= lo * NEW_LOW:
        k, why = ST_FALL, "لسه نازل: كسر حزام الأدنى (السعر عند أدنى ٥٢ أسبوع) ومفيش تقاطع."
    elif turn is None:
        k, why = ST_UNK2, "مش معروف: مفيش متوسط ٢٠ يوم أو حجم للمقارنة."
    elif turn:
        k, why = ST_READY, ("جاهز: الخمس شروط الآلية اتحققت والتقاطع اتأكد — فوق المتوسط أو فوق أعلى ٥ جلسات، "
                            "والحجم فوق متوسط ١٠ أيام.")
    elif price_turn is False:
        k, why = ST_FALL, "لسه نازل: تحت متوسط ٢٠ يوم وتحت أعلى هاي ٥ جلسات — الترند لسه نازل."
    else:
        k, why = ST_CAND, ("مرشح: الشروط الخمسة اتحققت والسعر بدأ يلف، بس الحجم مش فوق متوسط ١٠ أيام "
                           "فالتقاطع لسه مش مؤكد.")
    return {"k": k, "why": why, "c": conds, "gate": gate,
            "turn": turn, "price_turn": price_turn, "vol_hot": vol_hot,
            "drop_ok": drop_ok, "near_ok": near_ok, "liq_ok": liq_ok}


def analyse(sym, rec, universe):
    rec = rec or {}
    close = num(rec.get("close"))
    qs = [q1_business(rec), q2_earnings(rec), q3_valuation(rec, universe),
          q4_catalyst(rec), q5_exit(rec, close)]
    vol0 = num(rec.get("volume"))
    liq0 = (close * vol0) if (close and vol0) else None
    hi52 = num(rec.get("price_52_week_high"))
    lo52 = num(rec.get("price_52_week_low"))
    stt = classify(rec, qs[1], qs[2], close, liq0)
    sc = {ST_PASS: 0, ST_FAIL: 0, ST_UNK: 0}
    for q in qs:
        sc[q["s"]] = sc.get(q["s"], 0) + 1
    return {
        "s": sym,
        "n": (rec.get("description") or "").strip(),
        "sec": (rec.get("sector") or "").strip(),
        "c": close,
        "ch": num(rec.get("change")),
        "m1": num(rec.get("Perf.1M")),
        "m3": num(rec.get("Perf.3M")),
        "eq": num(rec.get("earnings_per_share_diluted_yoy_growth_fq")),
        "eqt": num(rec.get("earnings_per_share_diluted_yoy_growth_ttm")),
        "nq": num(rec.get("net_income_yoy_growth_fq")),
        "ni": num(rec.get("net_income_ttm")),
        "rev": num(rec.get("total_revenue_ttm")),
        "pe": num(rec.get("price_earnings_ttm")),
        "rv": num(rec.get("relative_volume_10d_calc")),
        "liq": liq0,
        "mc": num(rec.get("market_cap_basic")),
        "q": qs,
        "sc": {"p": sc[ST_PASS], "f": sc[ST_FAIL], "u": sc[ST_UNK]},
        # ---- نطاق ٥٢ أسبوع + الحالة
        "hi": hi52,
        "lo": lo52,
        "frh": ((close / hi52 - 1) * 100) if (close and hi52 and hi52 > 0) else None,
        "frl": ((close / lo52 - 1) * 100) if (close and lo52 and lo52 > 0) else None,
        "sma": num(rec.get("SMA20")),
        "h5": num(rec.get("High.5D")),
        "av": num(rec.get("average_volume_10d_calc")),
        "st": stt,
    }

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#0f1420;color:#e8edf5;font-family:"Segoe UI","Noto Sans Arabic","Tahoma",sans-serif;line-height:1.6}
.wrap{max-width:1600px;margin:0 auto;padding:20px 16px 70px}
h1{font-size:25px;margin:0 0 4px}
h2{font-size:18px;margin:26px 0 8px;border-right:4px solid #3d7eff;padding-right:10px}
.sub{color:#93a1b8;font-size:13px;margin-bottom:14px}
.banner{border-radius:10px;padding:12px 14px;margin:12px 0;font-size:14px}
.b-quiet{background:#12261c;border:1px solid #2f7d4f}
.b-info{background:#141c2e;border:1px solid #2a3a5c}
.cards{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
.card{background:#141a28;border:1px solid #222c42;border-radius:10px;padding:10px 14px;min-width:130px}
.card .k{color:#93a1b8;font-size:12px}
.card .v{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
.controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center;background:#141a28;border:1px solid #222c42;border-radius:10px;padding:10px;margin:10px 0}
.controls input[type=search],.controls select{background:#0f1420;color:#e8edf5;border:1px solid #2c3a56;border-radius:8px;padding:7px 9px;font-size:13px;font-family:inherit}
.controls input[type=search]{min-width:210px}
.controls label{font-size:13px;color:#c3d0e4;display:flex;align-items:center;gap:5px;cursor:pointer}
.btn{background:#1c2436;color:#c3d0e4;border:1px solid #2c3a56;border-radius:8px;padding:7px 11px;font-size:13px;cursor:pointer;font-family:inherit}
.btn:hover{background:#243050}
.tblwrap{overflow:auto;max-height:none;border:1px solid #222c42;border-radius:10px}
table{width:100%;border-collapse:separate;border-spacing:0;font-size:13px;background:#141a28}
thead th{position:sticky;background:#1b2334;color:#a9b8d0;font-weight:600;font-size:12px;padding:8px 6px;text-align:center;border-bottom:1px solid #2c3a56;z-index:2}
thead tr.g th{top:0;z-index:3;background:#232d43;font-size:12.5px;color:#dbe4f2;border-bottom:1px solid #2c3a56}
thead tr.h th{top:33px}
thead th.sortable{cursor:pointer;user-select:none;white-space:nowrap}
thead th.sortable:hover{background:#28324a;color:#fff}
thead th .ar{color:#5ee39b;font-size:11px}
tbody td{padding:7px 6px;border-bottom:1px solid #1e2739;vertical-align:middle;text-align:center}
tbody tr:hover td{background:#182033}
td.sym{text-align:right;white-space:nowrap}
.sym b{font-size:14px;color:#fff}
.nm{color:#8b9ab3;font-size:11px;max-width:250px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.num{font-variant-numeric:tabular-nums;direction:ltr;unicode-bidi:isolate}
.up{color:#5ee39b}.down{color:#ff7b7b}.flat{color:#9fb0c9}.na{color:#5c6a83}
.chip{display:inline-flex;align-items:center;gap:4px;border:0;padding:2px 9px;border-radius:99px;font-size:11.5px;font-weight:700;white-space:nowrap;cursor:pointer;font-family:inherit}
.st-pass.chip{background:#12402a;color:#5ee39b}
.st-fail.chip{background:#4a1418;color:#ff8a8a}
.st-unknown.chip{background:#43350f;color:#ffcf6b}
.st-manual.chip{background:#152a4d;color:#7fb2ff}
.chip:hover{filter:brightness(1.35)}
.scorebtn{background:#1c2436;color:#e8edf5;border:1px solid #35476b;border-radius:8px;padding:4px 9px;font-size:12.5px;font-weight:700;cursor:pointer;font-family:inherit;font-variant-numeric:tabular-nums}
.scorebtn:hover{background:#28324a}
.scorebtn b{font-size:15px}
.mini{display:block;font-size:10.5px;color:#8b9ab3;font-weight:400;margin-top:1px;font-variant-numeric:tabular-nums}
.legend{background:#141a28;border:1px solid #222c42;border-radius:10px;padding:12px 14px;margin:10px 0;font-size:13px;color:#c3d0e4}
.legend .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0}
.legend ul{margin:6px 0 0 0;padding-right:18px}
.legend li{margin-bottom:3px}
.foot{margin-top:26px;color:#7e8da6;font-size:12px;border-top:1px solid #222c42;padding-top:14px}
.foot ul{margin:6px 0 0 0;padding-right:18px}
.foot li{margin-bottom:4px}
.ov{position:fixed;inset:0;background:rgba(6,9,15,.78);display:none;align-items:center;justify-content:center;padding:18px;z-index:50}
.ov.on{display:flex}
.modal{background:#161d2c;border:1px solid #2c3a56;border-radius:14px;max-width:620px;width:100%;max-height:86vh;overflow:auto;padding:18px 18px 20px;box-shadow:0 18px 50px rgba(0,0,0,.55)}
.modal h3{margin:0 0 2px;font-size:18px;color:#fff}
.modal .mname{color:#8b9ab3;font-size:12px;margin-bottom:10px}
.modal .facts{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 12px}
.modal .fact{background:#0f1420;border:1px solid #222c42;border-radius:8px;padding:5px 9px;font-size:12px;color:#c3d0e4}
.modal .qrow{border-top:1px solid #222c42;padding:10px 0 4px}
.modal .qrow .qt{font-size:13.5px;color:#dbe4f2;font-weight:600;margin-bottom:4px}
.modal .qrow p{margin:6px 0 0;font-size:13px;color:#b6c4da}
.modal .basis{font-size:11px;color:#8b9ab3;margin-right:6px}
.modal .close{float:left;background:#1c2436;border:1px solid #2c3a56;color:#c3d0e4;border-radius:8px;padding:5px 10px;cursor:pointer;font-family:inherit;font-size:13px}
.modal .sum{margin:10px 0 0;font-size:13px;color:#c3d0e4}
.emptymsg{padding:20px;text-align:center;color:#93a1b8}
.st-ready.chip{background:#0e3a24;color:#5ee39b;border:1px solid #2f7d4f}
.st-candidate.chip{background:#152a4d;color:#7fb2ff;border:1px solid #2c4a7a}
.st-falling.chip{background:#4a1418;color:#ff8a8a;border:1px solid #7a2a2f}
.st-unknown.chip{background:#43350f;color:#ffcf6b;border:1px solid #6e5a1c}
.st-out.chip{background:#1a2130;color:#93a1b8;border:1px solid #2a3448}
.chip.st-ready{font-weight:700}
.tvbtn{display:inline-flex;align-items:center;gap:3px;background:#0f2f45;color:#7fd1ff;border:1px solid #1d4d6e;border-radius:7px;padding:3px 8px;font-size:11.5px;font-weight:700;text-decoration:none;white-space:nowrap;font-family:inherit}
.tvbtn:hover{background:#15455f;color:#c8ecff}
.cards.states .card{cursor:pointer;border-width:1px}
.cards.states .card:hover{filter:brightness(1.25)}
.cards.states .card.on{border-color:#3d7eff;box-shadow:0 0 0 1px #3d7eff inset}
.cards.states .card .v.s-ready{color:#5ee39b}.cards.states .card .v.s-candidate{color:#7fb2ff}
.cards.states .card .v.s-falling{color:#ff8a8a}.cards.states .card .v.s-unknown{color:#ffcf6b}
.cards.states .card .v.s-out{color:#93a1b8}
.readylist{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.rcard.near{background:#141a28;border:1px solid #2c3a56}
.rcard{background:#101c18;border:1px solid #2f7d4f;border-radius:10px;padding:10px 12px;min-width:220px;flex:0 1 260px}
.rcard .rh{display:flex;align-items:center;gap:8px;justify-content:space-between;margin-bottom:4px}
.rcard .rs{font-size:17px;font-weight:800;color:#fff}
.rcard .rn{font-size:11px;color:#8b9ab3;margin-bottom:6px;max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rcard .rf{font-size:11.5px;color:#c3d0e4;display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}
.rcard .rf span{background:#0f1420;border:1px solid #222c42;border-radius:6px;padding:2px 6px;font-variant-numeric:tabular-nums}
.rcard .ra{display:flex;gap:6px;align-items:center}
.ruleq{background:#0f1420;border:1px solid #222c42;border-radius:8px;padding:8px 10px;font-size:12px;color:#b6c4da;margin:8px 0}
.condrow{border-top:1px solid #222c42;padding:8px 0 6px;display:flex;gap:8px;align-items:flex-start}
.condrow .cn{flex:1}
.condrow b{font-size:13px;color:#dbe4f2;font-weight:600}
.condrow .cv{font-size:12px;color:#a9b8d0;margin-top:3px;line-height:1.5}
.condrow .chip{flex:0 0 auto}
.hintline{background:#141c2e;border:1px solid #2a3a5c;border-radius:8px;padding:8px 10px;font-size:12px;color:#c3d0e4;margin-top:10px}
td.sym{position:sticky;right:0;background:#141a28;z-index:1}
tbody tr:hover td.sym{background:#182033}
@media(max-width:820px){td.sym{max-width:120px}}
@media(max-width:820px){.nm{max-width:130px}.wrap{padding:14px 8px 50px}}
"""
JS = r"""
const QT = __QT__;
const SL = __SL__;
const MK = __MK__;
const BM = __BM__;
const D = __DATA__;
const META = __META__;
const STL = __STL__;
const SMK = __SMK__;
const RULE = __RULE__;
const TVB = 'https://www.tradingview.com/chart/?symbol=';
const SECTORS = META.sectors;
const SRANK = {ready:4, candidate:3, falling:2, unknown:1, out:0};

let sortKey = 'score', sortDir = -1, term = '', sector = '', minScore = 0,
    stateF = '', fellImp = false;

function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function pctTxt(v){ if(v==null||isNaN(v)) return '<span class="na">—</span>';
  var c = v>0?'up':(v<0?'down':'flat'); var s = (v>0?'+':'')+v.toFixed(1)+'%';
  return '<span class="'+c+'">'+s+'</span>'; }
function pctRaw(v){ if(v==null||isNaN(v)) return '—'; return (v>0?'+':'')+v.toFixed(1)+'%'; }
function money(v){ if(v==null||isNaN(v)) return '—';
  if(Math.abs(v)>=1e9) return (v/1e9).toFixed(1)+' مليار';
  return (v/1e6).toFixed(1)+' مليون'; }
function priceTxt(v){ return (v==null||isNaN(v))?'—':v.toFixed(2); }

function val(r,k){
  if(k==='sym') return r.s;
  if(k==='st') return SRANK[r.st]||0;
  if(k==='score') return r.sc.p*100;                  /* عدد الأسئلة اللي نجحت */
  if(k==='fail') return r.sc.f;
  if(k==='sec') return r.sec||'';
  if(k.charAt(0)==='q' && k.length===2){ var RANK={pass:3,manual:2,unknown:1,fail:0};
    return RANK[r.q[+k.charAt(1)].s]; }
  return r[k];
}
function isNil(v){ return v==null || v==='' || (typeof v==='number'&&isNaN(v)); }
function cmpv(x,y){
  if(typeof x==='string'||typeof y==='string') return String(x).localeCompare(String(y));
  return x-y;
}

function filtered(){
  var t = term.trim().toLowerCase();
  var out = D.filter(function(r){
    if(sector && (r.sec||'')!==sector) return false;
    if(minScore && r.sc.p < minScore) return false;
    if(stateF && r.st !== stateF) return false;
    if(fellImp && !(r.m3!=null && !isNaN(r.m3) && r.m3<=-20 && r.nq!=null && !isNaN(r.nq) && r.nq>0)) return false;
    if(t){
      var hay = (r.s+' '+(r.n||'')+' '+(r.sec||'')).toLowerCase();
      if(hay.indexOf(t)<0) return false;
    }
    return true;
  });
  out.sort(function(a,b){
    var x = val(a,sortKey), y = val(b,sortKey);
    var xn = isNil(x), yn = isNil(y);
    if(xn!==yn) return xn ? 1 : -1;        /* الفاضي آخر الجدول في الاتجاهين */
    if(!xn){ var c = cmpv(x,y); if(c) return sortDir*c; }
    var la = val(a,'liq'), lb = val(b,'liq');
    if(isNil(la)!==isNil(lb)) return isNil(la) ? 1 : -1;
    if(!isNil(la)){ var t = cmpv(lb,la); if(t) return t; }   /* تعادل → الأعلى سيولة الأول */
    return 0;
  });
  return out;
}

function nearTxt(v){
  if(v==null||isNaN(v)) return '<span class="na">—</span>';
  var c = v<0?'down':(v>0?'up':'flat');
  return '<span class="'+c+'">'+(v>0?'+':'')+v.toFixed(1)+'%</span>';
}
function tvLink(sym){
  return '<a class="tvbtn" href="'+TVB+encodeURIComponent('EGX:'+sym)+'" target="_blank" '
    +'rel="noopener noreferrer" title="افتح شارت '+esc(sym)+' على TradingView">TV ↗</a>';
}
function stateChip(r){
  var k = r.st||'unknown';
  var out = '<button class="chip st-'+k+'" onclick="stateModal(\''+r.s+'\')" '
    +'title="اضغط تشوف الشروط السبعة بالأرقام">'+(SMK[k]||'')+' '+(STL[k]||k)+'</button>';
  return out;
}

function chip(r,i){
  var q=r.q[i];
  return '<button class="chip st-'+q.s+'" onclick="one(\''+r.s+'\','+i+')" title="اضغط للشرح">'
    + MK[q.s]+' '+SL[q.s]+'</button>';
}

function render(){
  var rows = filtered();
  var h = [];
  for(var j=0;j<rows.length;j++){
    var r = rows[j];
    var ch = r.ch, m1 = r.m1, m3 = r.m3;
    h.push('<tr>');
    h.push('<td class="sym">'+'<b>'+esc(r.s)+'</b> '
      +tvLink(r.s)
      +'<div class="nm" title="'+esc(r.n)+'">'+esc(r.n||'')+'</div>'
      +'<div class="nm">'+esc(r.sec||'')+'</div></td>');
    h.push('<td>'+stateChip(r)+'</td>');
    h.push('<td class="num">'+priceTxt(r.c)+'</td>');
    h.push('<td class="num">'+pctTxt(ch)+'</td>');
    h.push('<td class="num">'+pctTxt(m1)+'</td>');
    h.push('<td class="num">'+pctTxt(m3)+'</td>');
    h.push('<td class="num">'+pctTxt(r.eq)+'</td>');
    for(var i=0;i<5;i++) h.push('<td>'+chip(r,i)+'</td>');
    var mini = [];
    if(r.sc.f) mini.push('✘'+r.sc.f);
    if(r.sc.u) mini.push('؟'+r.sc.u);
    h.push('<td><button class="scorebtn" onclick="all(\''+r.s+'\')" title="اضغط للتفاصيل">'
      +'<b>'+r.sc.p+'</b>/5'+(mini.length?'<span class="mini">'+mini.join(' · ')+'</span>':'')+'</button></td>');
    h.push('<td class="num">'+nearTxt(r.frh)+'</td>');
    h.push('<td class="num">'+nearTxt(r.frl)+'</td>');
    h.push('<td class="num">'+money(r.liq)+'</td>');
    h.push('</tr>');
  }
  document.getElementById('tb').innerHTML = h.length ? h.join('') :
    '<tr><td colspan="16" class="emptymsg">مفيش أسهم مطابقة للفلتر ده.</td></tr>';
  document.getElementById('shown').textContent = rows.length;
  var strong = rows.filter(function(r){return r.sc.p>=4;}).length;
  document.getElementById('strong').textContent = strong;
  document.querySelectorAll('thead th.sortable').forEach(function(th){
    var k = th.getAttribute('data-k');
    var a = th.querySelector('.ar');
    if(a) a.remove();
    if(k===sortKey){
      var s = document.createElement('span');
      s.className='ar';
      s.textContent = sortDir>0 ? ' ▲' : ' ▼';
      th.appendChild(s);
    }
  });
}

function sortBy(k){
  if(sortKey===k){ sortDir = -sortDir; } else { sortKey = k; sortDir = (k==='sym'||k==='sec')?1:-1; }
  render();
}

function facts(r){
  var f = [];
  f.push('السعر '+priceTxt(r.c));
  f.push('اليوم '+pctRaw(r.ch));
  f.push('شهر '+pctRaw(r.m1));
  f.push('٣ شهور '+pctRaw(r.m3));
  if(r.eq!=null) f.push('ربح الربع '+pctRaw(r.eq));
  return '<div class="facts">'+f.map(function(x){return '<span class="fact">'+esc(x)+'</span>';}).join('')+'</div>';
}

function openModal(html){
  document.getElementById('mbody').innerHTML = html;
  document.getElementById('ov').classList.add('on');
}
function closeModal(){ document.getElementById('ov').classList.remove('on'); }

function one(sym,i){
  var r = D.find(function(x){return x.s===sym;}); if(!r) return;
  var q = r.q[i];
  openModal('<button class="close" onclick="closeModal()">إغلاق ✕</button>'
    +'<h3>'+esc(sym)+'</h3><div class="mname">'+esc(r.n||'')+(r.sec?' · '+esc(r.sec):'')+'</div>'
    +facts(r)
    +'<div class="qrow"><div class="qt">'+esc(QT[i])+'</div>'
    +'<div><span class="chip st-'+q.s+'">'+MK[q.s]+' '+SL[q.s]+'</span>'
    +'<span class="basis">'+esc(BM[q.b]||'')+'</span></div>'
    +'<p>'+esc(q.x)+'</p></div>');
}

function all(sym){
  var r = D.find(function(x){return x.s===sym;}); if(!r) return;
  var h = ['<button class="close" onclick="closeModal()">إغلاق ✕</button>',
    '<h3>'+esc(sym)+' — '+r.sc.p+' من ٥</h3>',
    '<div class="mname">'+esc(r.n||'')+(r.sec?' · '+esc(r.sec):'')+'</div>', facts(r)];
  for(var i=0;i<5;i++){
    var q=r.q[i];
    h.push('<div class="qrow"><div class="qt">'+esc(QT[i])+'</div>'
      +'<div><span class="chip st-'+q.s+'">'+MK[q.s]+' '+SL[q.s]+'</span>'
      +'<span class="basis">'+esc(BM[q.b]||'')+'</span></div>'
      +'<p>'+esc(q.x)+'</p></div>');
  }
  h.push('<div class="sum">المجموع: <b>'+r.sc.p+'</b> نجح · <b>'+r.sc.f+'</b> فشل · <b>'+r.sc.u
    +'</b> مش معروف.</div>');
  openModal(h.join(''));
}

function stateModal(sym){
  var r = D.find(function(x){return x.s===sym;}); if(!r) return;
  var h = ['<button class="close" onclick="closeModal()">إغلاق ✕</button>',
    '<h3>'+esc(sym)+' — '+(STL[r.st]||r.st)+'</h3>',
    '<div class="mname">'+esc(r.n||'')+(r.sec?' · '+esc(r.sec):'')+'</div>', facts(r)];
  h.push('<div class="ruleq"><b>الحالة:</b> '+esc(r.stt.why)+'</div>');
  h.push('<div class="ruleq"><b>القاعدة:</b> '+esc(RULE)+'</div>');
  for(var i=0;i<r.stt.c.length;i++){
    var x = r.stt.c[i];
    h.push('<div class="condrow"><span class="chip st-'+x.s+'">'+(MK[x.s]||'·')+'</span>'
      +'<div class="cn"><b>'+(i+1)+'. '+esc(x.t)+'</b><div class="cv">'+esc(x.v)+'</div></div></div>');
  }
  h.push('<div class="hintline"><b>حدود لازم تعرفها:</b> «أعلى ٥ جلسات» هنا معناه أعلى <b>هاي</b> في آخر ٥ جلسات (المصدر مش بيوفر أعلى إغلاق)، فده أشد شوية من شرط «أعلى إغلاق». وكل الشروط الستة بتتحسب من بيانات المصدر — مفيش شرط بيحتاج إدخال من حد.</div>');
  openModal(h.join(''));
}

document.addEventListener('keydown',function(e){ if(e.key==='Escape') closeModal(); });
document.getElementById('ov').addEventListener('click',function(e){ if(e.target.id==='ov') closeModal(); });

document.getElementById('q').addEventListener('input',function(e){ term=e.target.value; render(); });
document.getElementById('sec').addEventListener('change',function(e){ sector=e.target.value; render(); });
document.getElementById('ms').addEventListener('change',function(e){ minScore=+e.target.value; render(); });
document.getElementById('stf').addEventListener('change',function(e){ stateF=e.target.value; syncCards(); render(); });
document.getElementById('fi').addEventListener('change',function(e){ fellImp=e.target.checked; render(); });
function syncCards(){
  document.querySelectorAll('.cards.states .card').forEach(function(c){
    c.classList.toggle('on', (c.getAttribute('data-st')||'')===stateF);
  });
}
document.querySelectorAll('.cards.states .card').forEach(function(c){
  c.addEventListener('click',function(){
    var v = c.getAttribute('data-st')||'';
    stateF = (stateF===v) ? '' : v;
    document.getElementById('stf').value = stateF;
    syncCards(); render();
  });
});
document.getElementById('reset').addEventListener('click',function(){
  term=''; sector=''; minScore=0; sortKey='score'; sortDir=-1; stateF=''; fellImp=false;
  document.getElementById('q').value=''; document.getElementById('sec').value='';
  document.getElementById('ms').value='0';
  document.getElementById('stf').value=''; document.getElementById('fi').checked=false;
  syncCards(); render();
});
document.querySelectorAll('thead th.sortable').forEach(function(th){
  th.addEventListener('click',function(){ sortBy(th.getAttribute('data-k')); });
});
syncCards();
render();
"""


# ---------------------------------------------------------------- الصفحة

def _rcard(r, note="", near=False):
    bits = []
    if r["c"] is not None:
        bits.append("<span>سعر <bdi>%.2f</bdi></span>" % r["c"])
    if r["frh"] is not None:
        bits.append("<span>من أعلى ٥٢ <bdi>%+.1f%%</bdi></span>" % r["frh"])
    if r["frl"] is not None:
        bits.append("<span>من أدنى ٥٢ <bdi>%+.1f%%</bdi></span>" % r["frl"])
    if r["liq"] is not None:
        bits.append("<span>تداول <bdi>%s</bdi></span>" % egp(r["liq"]))
    k = r["st"]["k"]
    out = ['<div class="rcard%s">' % (" near" if near else ""),
           '<div class="rh"><span class="rs">%s</span><span class="chip st-%s">%s %s</span></div>'
           % (html_esc(r["s"]), k, STATE_MARK[k], html_esc(STATE_LABEL[k])),
           '<div class="rn" title="%s">%s</div>' % (html_esc(r["n"]), html_esc(r["n"] or "")),
           '<div class="rf">%s</div>' % "".join(bits),
           '<div class="ra"><a class="tvbtn" href="https://www.tradingview.com/chart/?symbol=EGX%%3A%s" '
           'target="_blank" rel="noopener noreferrer" title="شارت %s على TradingView">TV ↗</a></div>'
           % (r["s"], html_esc(r["s"]))]
    if note:
        out.append('<div class="cv" style="margin-top:6px">%s</div>' % html_esc(note))
    out.append('</div>')
    return "".join(out)


def ready_block(rows, data_date):
    """قسم «جاهز النهاردة» — بيتولد من نفس بيانات الجدول، مش بيفلتر."""
    ready = [r for r in rows if r["st"]["k"] == ST_READY]
    ready.sort(key=lambda r: (-(r["liq"] or 0), r["s"]))
    h = ['<h2 id="ready">جاهز النهاردة — الشروط الستة كاملة</h2>']
    if ready:
        h.append('<div class="readylist">')
        for r in ready[:12]:
            h.append(_rcard(r))
        h.append('</div>')
        if len(ready) > 12:
            h.append('<div class="sub">وفيه %d سهم كمان بنفس الحالة — استخدم فلتر الحالة فوق.</div>'
                     % (len(ready) - 12))
    else:
        near = [r for r in rows if r["st"]["gate"] and r["st"]["k"] != ST_READY]
        near.sort(key=lambda r: (-STATE_RANK.get(r["st"]["k"], 0), -(r["liq"] or 0)))
        h.append('<div class="banner b-info"><b>مفيش سهم كامل النهاردة.</b> '
                 'مفيش سهم عدّى الشروط الستة كلها على بيانات آخر إغلاق %s. '
                 'دي أقرب الأسماء اللي عدّت بوابات السعر والسيولة وواقفة على شرط أو اتنين:</div>'
                 % html_esc(data_date))
        if near:
            h.append('<div class="readylist">')
            for r in near[:6]:
                h.append(_rcard(r, r["st"]["why"], near=True))
            h.append('</div>')
        else:
            h.append('<div class="banner b-quiet">ولا فيه سهم عدّى بوابات السعر والسيولة في البيانات دي.</div>')
    return "".join(h)



def render_html(path, rows, fetched_at, data_date, counts):
    data = []
    for r in rows:
        d = {k: r[k] for k in ("s", "n", "sec", "c", "ch", "m1", "m3", "eq", "nq",
                               "ni", "rev", "pe", "rv", "liq", "mc", "q", "sc",
                               "hi", "lo", "frh", "frl", "sma", "h5", "av", "st")}
        d["stt"] = d["st"]
        d["st"] = r["st"]["k"]
        data.append(d)
    sectors = sorted({(r["sec"] or "") for r in rows if (r["sec"] or "")})
    meta = {"dataDate": data_date, "fetchedAt": fetched_at, "sectors": sectors}
    js = (JS.replace("__QT__", json.dumps(Q_TITLES, ensure_ascii=False))
            .replace("__SL__", json.dumps(ST_LABEL, ensure_ascii=False))
            .replace("__MK__", json.dumps(ST_MARK, ensure_ascii=False))
            .replace("__BM__", json.dumps(BASIS_LABEL, ensure_ascii=False))
            .replace("__STL__", json.dumps(STATE_LABEL, ensure_ascii=False))
            .replace("__SMK__", json.dumps(STATE_MARK, ensure_ascii=False))
            .replace("__RULE__", json.dumps(RULE_TEXT, ensure_ascii=False))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__META__", json.dumps(meta, ensure_ascii=False).replace("</", "<\\/")))

    sec_opts = "".join('<option value="%s">%s</option>' % (html_esc(s), html_esc(s)) for s in sectors)
    h = ['<!DOCTYPE html><html dir="rtl" lang="ar"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '<link rel="icon" href="data:,">',
         '<meta name="description" content="فلتر الأسهم المصرية: كل أسهم البورصة المصرية في جدول واحد مع الحالة ونطاق ٥٢ أسبوع. أداة بحث، مش توصية استثمارية.">',
         '<title>فلتر الأسهم المصرية — كل السوق + الحالة</title><style>' + CSS + '</style></head><body><div class="wrap">',
         '<h1>فلتر الأسهم المصرية — كل السوق + الحالة</h1>',
         '<div class="sub">كل الأسهم المقيدة في البورصة المصرية · الخمس أسئلة · <b>الحالة (٦ شروط)</b> · '
         'نطاق ٥٢ أسبوع · زرار شارت لكل سهم · اضغط على أي عنوان عمود للترتيب<br>'
         'آخر إغلاق في البيانات: <b dir="ltr" style="color:#e8edf5;font-size:15px">' + html_esc(data_date) + '</b> &nbsp;·&nbsp; '
         'اتولّد <span dir="ltr">' + html_esc(fetched_at) + '</span><br>'
         'المصدر: TradingView (متأخر ١٥ دقيقة) &nbsp;·&nbsp; الأداة للبحث والمقارنة، مش توصية شراء أو بيع</div>']

    stc = {}
    for r in rows:
        k = r["st"]["k"]
        stc[k] = stc.get(k, 0) + 1
    h.append('<h2 id="states">ملخص الحالة — دوس على أي رقم يفلتر الجدول</h2>')
    h.append('<div class="cards states">')
    for k in (ST_READY, ST_CAND, ST_FALL, ST_UNK2, ST_OUT):
        h.append('<div class="card" data-st="%s"><div class="k">%s %s</div>'
                 '<div class="v s-%s">%d</div></div>'
                 % (k, STATE_MARK[k], html_esc(STATE_LABEL[k]), k, stc.get(k, 0)))
    h.append('</div>')
    h.append('<div class="ruleq">%s</div>' % html_esc(RULE_TEXT))
    h.append(ready_block(rows, data_date))

    h.append('<div class="cards">'
             '<div class="card"><div class="k">أسهم في الجدول</div><div class="v" id="shown">0</div></div>'
             '<div class="card"><div class="k">عدّوا ٤ من ٥ أو أكتر</div><div class="v" id="strong">0</div></div>'
             '<div class="card"><div class="k">كل الأسهم المسحوبة</div><div class="v">%d</div></div>'
             '</div>' % counts["total"])

    h.append('<div class="legend"><b>معنى الألوان في الخمس أسئلة</b><div class="row">'
             '<span class="chip st-pass">✔ نجح</span> الأرقام بتقول إن السؤال عدّى'
             '<span class="chip st-fail">✘ فشل</span> الأرقام بتقول إنه فشل'
             '<span class="chip st-unknown">؟ مش معروف</span> مفيش بيانات كفاية أو الأساس مش سليم'
             '</div><ul>'
             '<li><b>المجموع</b> = عدد الأسئلة اللي نجحت من ٥. اللي جانب الرقم: ✘ فشل · ؟ مش معروف.</li>'
             '<li>اضغط على أي خلية في الأسئلة يفتحلك شرح مكتوب بالأرقام ليه السهم ده نجح أو فشل.</li>'
             '<li>الخمس أسئلة كلها بتتحسب من بيانات المصدر ببديل آلي: ربح الشركة للسؤال ١، '
             'حركة السعر والحجم للسؤال ٤، سهولة الخروج (السيولة) للسؤال ٥، ومكرر الربحية مقابل وسيط القطاع للسؤال ٣. '
             'الشرح بيقولك الرقم اللي اتحسب منه بالظبط.</li>'
             '<li>الأعمدة الأولى <b>تغير السعر</b> (اليوم / شهر / ٣ شهور) هي مكسب أو خسارة في السعر، '
             'والعمود اللي بعده <b>أرباح الشركة</b> حاجة تانية خالص: آخر ربع مقابل نفس الربع السنة اللي فاتت.</li>'
             '<li><b>عمود الحالة</b> (٦ شروط): '
             '<span class="chip st-ready">✔ جاهز</span> الشروط الخمسة الآلية اتحققت والتقاطع اتأكد · '
             '<span class="chip st-candidate">◐ مرشح</span> الشروط اتحققت والسعر بدأ يلف بس الحجم مش مؤكد · '
             '<span class="chip st-falling">↓ لسه نازل</span> الشروط اتحققت بس الترند لسه نازل أو كسر حزام الأدنى · '
             '<span class="chip st-unknown">؟ مش معروف</span> فيه رقم ناقص من المصدر · '
             '<span class="chip st-out">· مش في الشرط</span> السهم مش داخل في حالة الشراء أصلًا (زي مابينزلش ٢٠٪). '
             'اضغط على خلية الحالة يفتحلك الستة شروط بالأرقام وليه الحالة طلعت كده.</li>'
             '<li><b>من أعلى ٥٢ / من أدنى ٥٢</b>: بعد السعر عن أعلى وأدنى سعر في ٥٢ أسبوع بالنسبة المئوية، '
             'من نفس حقول المصدر (<span dir="ltr">price_52_week_high / price_52_week_low</span>).</li>'
             '<li><b>زرار TV</b> في كل صف بيفتح شارت السهم على TradingView في تاب جديد — '
             'الأداة نفسها مابتضيفش شارت مصغر جوه الصفحة.</li>'
             '</ul></div>')

    h.append('<div class="controls">'
             '<input type="search" id="q" placeholder="دور على سهم بالكود أو الاسم…">'
             '<select id="sec"><option value="">كل القطاعات</option>' + sec_opts + '</select>'
             '<select id="ms"><option value="0">كل الأسهم</option><option value="3">٣ نجح أو أكتر</option>'
             '<option value="4">٤ نجح أو أكتر</option><option value="5">٥ من ٥ بس</option></select>'
             '<select id="stf"><option value="">كل الحالات</option>'
             '<option value="ready">✔ جاهز</option><option value="candidate">◐ مرشح</option>'
             '<option value="falling">↓ لسه نازل</option><option value="unknown">؟ مش معروف</option>'
             '<option value="out">· مش في الشرط</option></select>'
             '<label title="التغير في ٣ شهور ٢٠٪- أو أقل، ونمو صافي الربح آخر ربع سنة على سنة موجب">'
             '<input type="checkbox" id="fi"> نزل ٢٠٪+ والأرباح بتتحسن</label>'
             '<button class="btn" id="reset">امسح الفلاتر والترتيب</button>'
             '</div>')
    h.append('<div class="ruleq"><b>فلتر «نزل ٢٠٪+ والأرباح بتتحسن» بيختار:</b> التغير في ٣ شهور '
             '<b>٢٠٪- أو أقل</b> <b>و</b> نمو صافي الربح في آخر ربع سنة على سنة <b>أكبر من صفر</b> '
             '(<span dir="ltr">Perf.3M &le; -20 &amp; net_income_yoy_growth_fq &gt; 0</span>). '
             'الأسهم اللي المصدر مش ناشر لها رقم الأرباح الربعية مابتتحسبش في الفلتر ده — '
             'ونصيبها في عمود الحالة إنها «مش معروف».</div>')


    def th(k, label, extra=""):
        return '<th class="sortable" data-k="%s"%s>%s</th>' % (k, extra, label)
    h.append('<div class="tblwrap"><table><thead>'
             '<tr class="g">'
             '<th rowspan="2" class="sortable" data-k="sym">السهم</th>'
             '<th rowspan="2" class="sortable" data-k="st" title="الحالة من الشروط الستة — اضغط على أي خلية حالة للشرح بالأرقام">الحالة</th>'
             '<th rowspan="2" class="sortable" data-k="c" title="آخر إغلاق في البيانات">السعر</th>'
             '<th colspan="3">تغير السعر (مكسب / خسارة)</th>'
             '<th colspan="1">أرباح الشركة</th>'
             '<th colspan="5">الخمس أسئلة — اضغط على الخلية للشرح</th>'
             '<th rowspan="2" class="sortable" data-k="score">المجموع</th>'
             '<th colspan="2">نطاق ٥٢ أسبوع</th>'
             '<th rowspan="2" class="sortable" data-k="liq" title="قيمة التداول في آخر جلسة: السعر × الكمية — مؤشر على سهولة الخروج">تداول اليوم</th>'
             '</tr><tr class="h">'
             + th("ch", "اليوم", ' title="تغير السعر في آخر جلسة موجودة في البيانات"')
             + th("m1", "شهر", ' title="تغير السعر في آخر شهر"')
             + th("m3", "٣ شهور", ' title="تغير السعر في آخر ٣ شهور"')
             + th("eq", "آخر ربع<br><span style='font-weight:400;font-size:10px'>مقابل نفس الربع</span>",
                  ' title="نمو ربح السهم في آخر ربع سنة مقابل نفس الربع من السنة اللي فاتت — ده أرباح الشركة، مش سعر السهم"')
             + ''.join('<th class="sortable" data-k="q%d" title="%s">%s</th>' % (i, html_esc(Q_TITLES[i]), t)
                       for i, t in enumerate(Q_SHORT))
             + th("frh", "من أعلى ٥٢", ' title="بعد السعر عن أعلى سعر في ٥٢ أسبوع بالنسبة المئوية (سالب دايمًا). -10% معناها السهم أقل ١٠٪ من أعلى قمة في السنة"')
             + th("frl", "من أدنى ٥٢", ' title="بعد السعر عن أدنى سعر في ٥٢ أسبوع بالنسبة المئوية (موجب دايمًا). +5% معناها السهم أعلى ٥٪ من أدنى قاع في السنة"')
             + '</tr></thead><tbody id="tb"></tbody></table></div>')

    h.append('<div class="foot"><b>حدود لازم تعرفها</b><ul>'
             '<li>البيانات متأخرة حوالي ١٥ دقيقة، والأرقام السنوية والفصلية بتتأخر عن إعلانات الشركات. '
             '"اليوم" هنا معناه آخر جلسة في البيانات (التاريخ فوق).</li>'
             '<li>مكرر الربحية منشور لحوالي ٧٨ سهم من ٢٩٨، فس٣ هيكون "مش معروف" في كتير من الأسهم. ده مقصود.</li>'
             '<li>أرقام المصدر نفسها فيها أخطاء أحيانًا، فراجع أي رقم قبل ما تعتمد عليه.</li>'
             '<li><b>عمود الحالة</b> بيتحسب من: س٢ وس٣ (نفس حساب الخمس أسئلة)، تغير ٣ شهور '
             '(<span dir="ltr">Perf.3M</span>)، السعر وأدنى ٥٢ أسبوع (<span dir="ltr">price_52_week_low</span>)، '
             'قيمة التداول (السعر × <span dir="ltr">volume</span>)، متوسط ٢٠ يوم (<span dir="ltr">SMA20</span>)، '
             'أعلى هاي آخر ٥ جلسات (<span dir="ltr">High.5D</span>)، والحجم مقابل متوسط ١٠ أيام '
             '(<span dir="ltr">relative_volume_10d_calc</span>). مفيش رقم مخترع: اللي المصدر مش ناشره بيطلع «مش معروف».</li>'
             '<li>«أعلى إغلاق في آخر ٥ جلسات»: المصدر بيوفر أعلى <b>سعر (هاي)</b> لآخر ٥ جلسات مش أعلى إغلاق، '
             'فالأداة بتستخدم أعلى هاي. ده أشد شوية من الشرط الأصلي — يعني ممكن تفوّت سهم لف فوق أعلى إغلاق '
             'بس لسه تحت أعلى هاي ٥ جلسات.</li>'
             '<li>زرار TV بيفتح <span dir="ltr">tradingview.com/chart/?symbol=EGX%3ACODE</span>.</li>'
             '<li><b>الأداة دي للبحث والمقارنة، مش توصية استثمارية</b>، ومش بتنفذ أي أوامر في أي وسيط.</li>'
             '<li dir="ltr" style="text-align:left">This page is generated automatically from TradingView data. '
             'It is not investment advice. Prices are delayed by about 15 minutes.</li>'
             '</ul></div>')

    h.append('</div><div class="ov" id="ov"><div class="modal" id="mbody"></div></div>')
    h.append('<script>' + js + '</script></body></html>')
    with io.open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(h))


def html_esc(v):
    return (str("" if v is None else v).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def main(argv=None):
    base = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description="EGX screener (public build): whole market, five questions, 6-condition state, 52-week range")
    ap.add_argument("--out", default=os.path.join(base, "index.html"))
    ap.add_argument("--from-json", default=None,
                    help="اقرا لقطة بيانات محفوظة (سطور السكانر زي ما هي) بدل الشبكة — للتجربة أو التوليد أوفلاين")
    ap.add_argument("--expect-date", default=None,
                    help="افشل من غير ما تكتب الصفحة لو تاريخ آخر إغلاق مش YYYY-MM-DD (للتشغيل المجدول)")
    ap.add_argument("--min-rows", type=int, default=200, help="أقل عدد أسهم مقبول في الصفحة (افتراضي ٢٠٠)")
    ap.add_argument("--retries", type=int, default=3, help="عدد محاولات السحب")
    ap.add_argument("--timeout", type=int, default=30, help="مهلة السحب بالثواني")
    ap.add_argument("--open", action="store_true", help="افتح الصفحة في المتصفح بعد التوليد")
    a = ap.parse_args(argv)

    try:
        if a.from_json:
            universe = load_snapshot(a.from_json)
            print("البيانات من لقطة محفوظة: %s" % a.from_json)
        else:
            universe = fetch_universe(timeout=a.timeout, retries=a.retries)
    except Exception as e:
        print("فشل جلب البيانات: %s" % e, file=sys.stderr)
        print("مفيش صفحة اتكتبت. شغّل تاني لما النت يرجع.", file=sys.stderr)
        return 3

    rows = [analyse(sym, universe[sym], universe) for sym in sorted(universe.keys())]

    # ---- حماية: مايتكتبش ملف ناقص أو قديم
    if len(rows) < a.min_rows:
        print("الأسهم في الصفحة %d، أقل من الحد %d — مش هكتب الصفحة." % (len(rows), a.min_rows),
              file=sys.stderr)
        return 4
    priced = sum(1 for r in rows if r["c"] is not None)
    if priced < len(rows) * 0.9:
        print("أسهم ليها سعر %d من %d — البيانات ناقصة، مش هكتب الصفحة." % (priced, len(rows)),
              file=sys.stderr)
        return 4
    dd = data_date_of(universe)
    if a.expect_date and dd.split(" ")[0] != a.expect_date:
        print("آخر إغلاق في البيانات %s، والمتوقع %s — البيانات قديمة، مش هكتب الصفحة."
              % (dd, a.expect_date), file=sys.stderr)
        return 5

    fetched_at = now_local().strftime("%Y-%m-%d %H:%M")
    tmp = a.out + ".tmp"
    render_html(tmp, rows, fetched_at, dd, {"total": len(rows)})
    size = os.path.getsize(tmp)
    if size < 50_000:
        print("الصفحة طلعت صغيرة بشكل غريب (%d بايت) — مش هكتبها." % size, file=sys.stderr)
        os.remove(tmp)
        return 4
    os.replace(tmp, a.out)

    stc = {}
    for r in rows:
        stc[r["st"]["k"]] = stc.get(r["st"]["k"], 0) + 1
    print("== فلتر الأسهم المصرية — %d سهم — بيانات %s — اتولدت %s ==" % (len(rows), dd, fetched_at))
    print("الحالة: " + " · ".join("%s %d" % (STATE_LABEL[k], stc.get(k, 0))
                                  for k in (ST_READY, ST_CAND, ST_FALL, ST_UNK2, ST_OUT)))
    ready = sorted([r for r in rows if r["st"]["k"] == ST_READY], key=lambda x: -(x["liq"] or 0))
    print("جاهز النهاردة: " + (", ".join(r["s"] for r in ready) if ready else "مفيش سهم كامل."))
    strong = [r for r in rows if r["sc"]["p"] >= 4]
    print("عدّوا ٤ من ٥ أو أكتر: %d سهم" % len(strong))
    print("الصفحة: %s (%d بايت)" % (a.out, size))
    if a.open:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(a.out))
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

