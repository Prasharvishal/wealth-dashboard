"""Local, responsive artwork and visual components for the family dashboard."""

from base64 import b64encode
from html import escape
from math import cos, sin, pi

import streamlit as st

COLORS = ["#52e3c2", "#8ba4ff", "#f4c47c", "#bf9afc", "#ff9588", "#63c2f6", "#cfe381"]

STYLES = """
<style>
[data-testid=stAppViewContainer], .stApp {
 color:#eef5ff;
 background:radial-gradient(ellipse 72% 620px at 85% -140px,#18354c66,transparent),
 radial-gradient(ellipse 65% 600px at 0% 0%,#10372d4d,transparent),#090f19;
 font-variant-numeric:tabular-nums;
}
[data-testid=stHeader]{background:#0a121ce8;backdrop-filter:blur(14px)}
.stMainBlockContainer.block-container,.block-container{padding:3.6rem 2.1rem 5rem;max-width:1220px}
[data-testid=stSidebar]{background:#0e1726;border-right:1px solid #233146}
.stApp :is(h1,h2,h3,h4){color:#f3f8ff;letter-spacing:-.033em;font-weight:650}
.stApp h3{font-size:clamp(1.55rem,3vw,2rem);padding:.4rem 0}
.stApp h4{font-size:1.14rem;padding:.44rem 0}
.stApp [data-testid=stCaptionContainer], .stApp [data-testid=stCaptionContainer] p, .stApp [data-testid=stCaptionContainer] *{color:#a4b7cc;line-height:1.55}
.stApp [data-testid=stWidgetLabel] p{color:#beccdd;font-weight:500}
.stApp div[data-testid=stMetric],.stApp [data-testid=stPlotlyChart],.stApp [data-testid=stForm],
.stApp [data-testid=stExpander] details{
 border:1px solid #253449;background:linear-gradient(125deg,#142134,#0f1828);
 box-shadow:0 8px 24px #03091328;border-radius:17px;
}
.stApp [data-testid=stPlotlyChart]{padding:0;overflow:hidden;background:#0f1929}
.stApp div[data-testid=stMetric]{padding:15px 17px;min-height:96px;box-shadow:inset 0 1px #ffffff06}
.stApp div[data-testid=stMetric]:hover{border-color:#466178}
.stApp div[data-testid=stMetricLabel] p{color:#adc0d6;font-size:.89rem;letter-spacing:0}
.stApp div[data-testid=stMetricValue]{font-size:clamp(1.3rem,2.1vw,1.75rem);letter-spacing:-.033em;color:#f1f6ff}
.stApp div[data-testid=stMetricValue] *{white-space:normal;overflow-wrap:anywhere}
.stApp [data-testid=stExpander] summary{font-weight:550;color:#d4e6fc}
.stApp [data-baseweb=select]>div,.stApp [data-baseweb=input],.stApp [data-baseweb=base-input]{background:#152338;border-radius:11px}
.stApp button:is([data-testid^=stBaseButton-],[kind=secondary]){border:1px solid #324764;background:#172740;border-radius:12px;color:#d9e8fd;min-height:43px}
.stApp button:is([data-testid^=stBaseButton-],[kind=secondary]):hover{border-color:#52e3c2;color:#85f1de;background:#163338}
.stApp [data-testid=stFormSubmitButton] button,.stApp button[kind=primary]{
 background:linear-gradient(102deg,#76efd3,#4ed6ca);color:#041e24;border:0;box-shadow:0 6px 18px #19e8b916}
.stApp [data-testid=stFormSubmitButton] button p,.stApp button[kind=primary] p{font-weight:680}
.stApp [data-testid=stAlertContainer]{border-radius:14px}
.stApp [data-testid=stAlertContainer] p{font-size:.91rem}
.stApp [data-testid=stDataFrame]{border-radius:12px;overflow:hidden}
.stApp hr{border-color:#26364a}
.mv-brand,.mv-word,.mv-state,.mv-key,.mv-leg,.mv-detail{display:flex;align-items:center}
.mv-brand{justify-content:space-between;gap:8px;min-height:44px}
.mv-word{gap:9px;font-size:1.09rem;font-weight:700;letter-spacing:.09em;color:#f4f9ff}
.mv-word b{font-weight:450;letter-spacing:-.025em;color:#b3c8dc}
.mv-word img{width:39px;height:39px}
.mv-state{gap:8px;color:#b8cce1;font-size:.82rem}
.mv-state i,.mv-key i{display:inline-block;width:8px;height:8px;background:#52e3c2;border-radius:50%;box-shadow:0 0 10px #52e3c24d}
.mv-label{font-size:.73rem;font-weight:650;letter-spacing:.135em;text-transform:uppercase;color:#94e4d8}
.mv-login{text-align:center;margin-bottom:3px}
.mv-login img{display:block;margin:auto;width:215px;height:auto}
.mv-login .mv-title{font-size:2rem;font-weight:700;letter-spacing:-.045em;margin:.3rem auto;color:#f1faff}
.mv-login .mv-title span{color:#65ddc7;font-size:1.2rem;vertical-align:top;letter-spacing:-.02em;margin-left:.3rem}
.mv-login .mv-sub{font-size:.96rem;color:#a8bcd2}
:is(.stApp,[data-testid=stAppViewContainer]):has(.mv-login){background:radial-gradient(ellipse 480px 340px at 50% 22%,#14555970,transparent),
 radial-gradient(ellipse 900px 580px at 50% 48%,#18265362,transparent),
 linear-gradient(90deg,#8fc7ff06 1px,transparent 1px) 0 0 / 42px 42px,
 linear-gradient(#8fc7ff06 1px,transparent 1px) 0 0 / 42px 42px,#080f1a}
.stApp:has(.mv-login) .block-container{max-width:500px;padding-top:clamp(3rem,8vh,6rem)}
.stApp:has(.mv-login) [data-testid=stForm]{padding:1.5rem 1.65rem 1.7rem;border-radius:23px;border-color:#33475d;background:linear-gradient(142deg,#182c40e6,#0e182bee);box-shadow:0 24px 75px #0005}
.stApp:has(.mv-login) [data-testid=stFormSubmitButton] button{margin-top:6px;min-height:48px}
.mv-hero{position:relative;isolation:isolate;border:1px solid #325067;border-radius:24px;padding:clamp(20px,3.1vw,41px);
 background:radial-gradient(ellipse 65% 120% at 89% 5%,#233f66a6,transparent),linear-gradient(112deg,#103237,#112439 50%,#101b2e);overflow:hidden}
.mv-hero:before{position:absolute;content:"";inset:0;z-index:-1;
 background:linear-gradient(#cfeeff0a 1px,transparent 1px) 0 0/28px 28px,linear-gradient(90deg,#cfeeff0a 1px,transparent 1px) 0 0/28px 28px;
 mask-image:linear-gradient(95deg,transparent 30%,black)}
.mv-split{display:grid;grid-template-columns:1.05fr .95fr;align-items:center;gap:1rem}
.mv-num{font-size:clamp(2rem,3.8vw,3.45rem);letter-spacing:-.035em;font-weight:650;color:#f4fbff;line-height:1.25;margin:10px 0 6px;overflow-wrap:anywhere}
.mv-detail{gap:1.8rem;margin-top:24px;flex-wrap:wrap}
.mv-small{color:#b5cbdd;font-size:.89rem}
.mv-detail strong,.mv-leg strong{display:block;color:#e6f6ff;font-size:1.12rem;font-weight:600;letter-spacing:-.015em}
.mv-model{display:grid;grid-template-columns:55% 45%;align-items:center}
.mv-model img{width:100%;max-height:215px;overflow:visible;filter:drop-shadow(0 17px 12px #0004)}
.mv-model img{transition:transform .19s ease;outline:none}
.mv-model img:hover{transform:translateY(-9px);filter:brightness(1.14)}
.mv-leg{justify-content:space-between;gap:.55rem;padding:6px 0}
.mv-key{gap:.52rem;color:#cbdbef;font-size:.87rem}
.mv-key i{flex-shrink:0;box-shadow:none}
.mv-leg strong{font-size:.9rem}
.mv-band{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,185px),1fr));gap:12px}
.mv-band.mv-horizons{grid-template-columns:repeat(4,minmax(0,1fr))}
.mv-horizons .mv-tile strong{color:#76efd3}
.mv-tile{padding:18px;border-radius:16px;border:1px solid #26394f;background:#101d2d}
.mv-tile strong{display:block;letter-spacing:-.035em;font-size:1.43rem;color:#f2f7ff;margin-bottom:3px}
.mv-track{height:5px;border-radius:9px;background:#253a51;margin-top:16px;overflow:hidden}
.mv-track div{height:100%;border-radius:9px}
 .mv-intel{position:relative;overflow:hidden;border:1px solid #385d69;border-radius:22px;padding:22px;background:radial-gradient(ellipse at 90% 0%,#335f6b88,transparent 65%),linear-gradient(125deg,#132d38,#13213a);box-shadow:0 13px 38px #050d1680}
.mv-intel-top{display:flex;align-items:center;justify-content:space-between;gap:12px}
.mv-intel-title{font-size:1.52rem;letter-spacing:-.04em;font-weight:680;color:#f2faff}
.mv-intel-live{color:#70ecd1;font-size:.77rem;letter-spacing:.04em}
.mv-intel-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:18px 0}
.mv-intel-stat{background:#09172288;border:1px solid #36505e;border-radius:14px;padding:13px}
.mv-intel-stat strong{display:block;color:#eff8ff;font-size:1.4rem;letter-spacing:-.035em}
.mv-intel-review{border-left:3px solid #f4c47c;padding-left:12px;color:#e8f2ff}
.mv-intel-review strong{display:block;margin-bottom:4px}
@media(max-width:760px){.mv-intel{padding:17px}.mv-intel-stat strong{font-size:1.2rem}.mv-intel-grid{gap:8px}.mv-intel-stat{padding:10px}.mv-intel-title{font-size:1.3rem}}
@media(max-width:1000px){.mv-split{grid-template-columns:1fr 1fr}.mv-model{grid-template-columns:50% 50%}.mv-detail{gap:.9rem}.mv-leg{padding:3px 0}}
@media(max-width:760px){
 .stMainBlockContainer.block-container,.block-container{padding:3.45rem 1rem 3rem}
 .mv-split{grid-template-columns:1fr}.mv-model{grid-template-columns:49% 51%}
 .mv-band.mv-horizons{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
 .mv-horizons .mv-tile{padding:13px}.mv-horizons .mv-tile strong{font-size:1.25rem}
 .mv-detail{margin-top:13px;gap:1.2rem}.mv-detail strong{font-size:1rem}
 .mv-hero{border-radius:18px;padding:19px}.mv-leg strong,.mv-key{font-size:.79rem}.mv-key{gap:6px}
 [data-testid=stHorizontalBlock]:has(.st-key-jump_13){display:grid;grid-template-columns:1.05fr .95fr 1fr;gap:6px}
 [data-testid=stHorizontalBlock]:has(.st-key-jump_13)>[data-testid=stColumn]{min-width:0;width:100%}
 [class*="st-key-jump_"] button p{font-size:.85rem}
 .stApp [data-testid=stNumberInput] input{font-size:16px}
 .stApp [data-testid=stTextInput] input{font-size:16px}
 .mv-word{font-size:.98rem;gap:6px}.mv-state{font-size:.72rem}.mv-brand{min-height:36px}
 .stApp div[data-testid=stMetric]{padding:12px;min-height:80px}
 .stApp div[data-testid=stMetricLabel] p{font-size:.8rem}
 .stApp div[data-testid=stMetricValue]{font-size:1.24rem}
 [data-testid=stHorizontalBlock]:has([data-testid=stMetric]):not(:has(input)) {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
 [data-testid=stHorizontalBlock]:has([data-testid=stMetric]):not(:has(input))>[data-testid=stColumn]{width:100%;min-width:0}
 [data-testid=stHorizontalBlock]:has([data-testid=stMetric]):not(:has(input))>[data-testid=stColumn]:last-child:nth-child(odd){grid-column:1/-1}
 .stApp:has(.mv-login) [data-testid=stForm]{padding:1.1rem}
 .mv-login img{width:170px}.mv-login .mv-title{font-size:1.8rem}.mv-login .mv-sub{font-size:.9rem}
}
@media(max-height:690px){.mv-login img{width:128px}.stApp:has(.mv-login) .block-container{padding-top:2.8rem}}
@media(prefers-reduced-motion:reduce){.mv-model img{transition:none}}
</style>
"""


def illustration(svg, alt):
    """Render local SVG as an image so Streamlit can sanitize the surrounding HTML."""
    document = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    data = b64encode(document.encode()).decode()
    return f'<img alt="{escape(alt)}" src="data:image/svg+xml;base64,{data}" />'


LOGO = """<svg viewBox="0 0 42 42" aria-hidden="true">
<path fill="#7c99ff" d="M4 33V10l6-3 11 12L32 7l6 3v23l-7 3V19L21 30 11 19v17Z"/>
<path fill="#65efd2" d="m4 10 6-3 11 12 11-12 6 3-17 20Z"/>
<path fill="#b0fff0" d="M4 10v23l7 3V18Z"/></svg>"""


def header():
    st.html(
        STYLES
        + f"""<div class="mv-brand"><div class="mv-word">{illustration(LOGO, "")} MAVI <b>Vault 2.0</b></div>
        <div class="mv-state"><i></i>Private workspace</div></div>"""
    )


def login():
    ticks = "".join(
        f'<path transform="rotate({i * 10})" d="M0 -40v{6 if i % 3 == 0 else 3}" />'
        for i in range(36)
    )
    dial = f"""<svg viewBox="0 0 260 191" role="img" aria-label="MAVI vault dial on a layered glass safe">
    <defs>
      <linearGradient id="mvlid" x2=".87" y2="1"><stop stop-color="#acfff5"/><stop offset=".4" stop-color="#1b928e"/><stop offset="1" stop-color="#254387"/></linearGradient>
      <linearGradient id="mvface" x2=".8" y2="1"><stop stop-color="#275c70"/><stop offset="1" stop-color="#101b39"/></linearGradient>
      <linearGradient id="mvmetal" x2=".9" y2=".7"><stop stop-color="#d4fffb"/><stop offset=".5" stop-color="#5ee6d7"/><stop offset="1" stop-color="#658be3"/></linearGradient>
    </defs>
    <ellipse cx="128" cy="167" rx="83" ry="14" fill="#080f19" opacity=".68"/>
    <g transform="translate(130 89) skewY(-9)">
    <rect x="-58" y="-56" width="142" height="130" rx="23" fill="#1d3561" stroke="#497fbc"/>
    <path d="M-72 -57Q-68 -71 -48 -71H48Q72 -70 82 -41L76 58 58 73 -62 52Z" fill="url(#mvlid)"/>
    <rect x="-76" y="-71" rx="20" width="141" height="132" stroke="url(#mvmetal)" stroke-width="2.4" fill="url(#mvface)"/>
    <rect x="-65" y="-60" rx="15" width="119" height="109" stroke="#6698b1" fill="#0d213a"/>
    <path stroke="url(#mvmetal)" stroke-width="8" stroke-linecap="round" d="M-66 -36v17m0 28v17"/>
    <g transform="translate(-8 -5)"><circle cx="3" cy="5" r="46" fill="#080f1d"/>
    <circle r="46" fill="url(#mvface)" stroke="url(#mvmetal)" stroke-width="3"/>
    <g stroke="#8deede" stroke-width="1.6">{ticks}</g>
    <circle r="29" stroke="#080f20" stroke-width="4" fill="url(#mvmetal)"/>
    <circle cx="-3" cy="-3" r="24" fill="#17395a" stroke="#8ff7ef"/>
    <path d="M-14 6V-12L-3 0 8 -12V6" stroke="#89f8dd" stroke-width="5" fill="none" stroke-linejoin="round"/>
    </g></g></svg>"""
    st.html(
        STYLES
        + f"""<div class="mv-login">
    {illustration(dial, "Layered vault dial")}
    <div class="mv-label">Family wealth</div><div class="mv-title" role="heading" aria-level="1" aria-label="MAVI Vault 2.0">MAVI Vault <span>2.0</span></div>
    <div class="mv-sub">Sign in to your private household dashboard</div></div>"""
    )


def allocation(values, fmt):
    """Orthographic projection of an extruded annulus, scaled to recorded assets."""
    data = sorted(((k, v) for k, v in values.items() if v > 0), key=lambda x: -x[1])
    if len(data) > 5:
        data = data[:4] + [("Remainder", sum(v for _, v in data[4:]))]
    total = sum(v for _, v in data)
    if not total:
        return ""
    arcs = []
    legend = []
    a = -pi / 2

    def point(t, r):
        return f"{122 + r * cos(t):.3f},{90 + 0.72 * r * sin(t):.3f}"

    for i, (name, value) in enumerate(data):
        share = value / total
        angle = 2 * pi * share
        gap = min(0.018, angle * 0.12)
        b = a + angle - gap
        begin = a + gap
        large = int(b - begin > pi)
        d = (
            f"M{point(begin, 101)} A101 72.72 0 {large} 1 {point(b, 101)} L{point(b, 58)} "
            f"A58 41.76 0 {large} 0 {point(begin, 58)} Z"
        )
        color = COLORS[i]
        tag = escape(name)
        sides = "".join(
            f'<path d="{d}" transform="translate(0 {k})" fill="{color}"/>'
            for k in range(17, 0, -2)
        )
        label = escape(f"{name} · {fmt(value)} · {share:.1%}")
        arcs.append(
            (
                sin((begin + b) / 2),
                f"""<g tabindex="0" role="img" aria-label="{label}"><title>{label}</title>
        <g style="filter:brightness(.57)">{sides}</g><path d="{d}" fill="{color}" stroke="#ffffff40" stroke-width="1"/></g>""",
            )
        )
        legend.append(
            f'<div class="mv-leg" title="{label}"><span class="mv-key"><i style="background:{color}"></i>{tag}</span><strong>{share:.1%}</strong></div>'
        )
        a += angle
    model = f"""<svg viewBox="0 0 244 193" aria-label="Asset allocation">
    {"".join(s for _, s in sorted(arcs))}</svg>"""
    return f"""<div class="mv-model">{illustration(model, "Asset allocation")}<div>{"".join(legend)}</div></div>"""


def hero(label, amount, sub, details, values, fmt):
    stats = "".join(
        f'<div><div class="mv-small">{escape(k)}</div><strong>{escape(v)}</strong></div>'
        for k, v in details
    )
    st.html(f"""<div class="mv-hero mv-split"><div><div class="mv-label">{escape(label)}</div>
    <div class="mv-num">{escape(amount)}</div><div class="mv-small">{escape(sub)}</div>
    <div class="mv-detail">{stats}</div></div>{allocation(values, fmt)}</div>""")


def dashboard(records, total, fmt):
    groups = {}
    for r in records:
        if (
            r["kind"] != "holding"
            or r["life"] != "Active"
            or r["role"] == "Separate trading"
        ):
            continue
        k = {
            "epf": "EPF",
            "stock": "Equity",
            "us_stock": "Equity",
            "etf": "ETFs",
            "mf": "Funds",
            "mutual_fund": "Funds",
            "post_office": "Fixed income",
            "fd": "Fixed income",
            "forex": "Currency",
        }.get(r["category"], r["role"])
        if r["role"] == "Mid-Cap":
            k = "Funds"
        if r["role"] == "Fixed":
            k = "Fixed income"
        groups[k] = groups.get(k, 0) + r["value"]
    hero(
        "Recorded net",
        fmt(total["net"]),
        "Household · Includes balances awaiting review",
        [
            ("Recorded assets", fmt(total["assets"])),
            ("Recorded debt", fmt(total["Loan"] + total["Personal loan"])),
        ],
        groups,
        fmt,
    )


def tiles(items, compact=False):
    html = ""
    for i, (title, amount, detail, fraction) in enumerate(items):
        bar = (
            ""
            if fraction is None
            else f'<div class="mv-track"><div style="width:{max(0, min(1, fraction)) * 100:.3f}%;background:{COLORS[i % len(COLORS)]}"></div></div>'
        )
        html += f'<div class="mv-tile"><div class="mv-small">{escape(title)}</div><strong>{escape(amount)}</strong><div class="mv-small">{escape(detail)}</div>{bar}</div>'
    style = "mv-band mv-horizons" if compact else "mv-band"
    st.html(f'<div class="{style}">{html}</div>')


def intelligence_panel(month, done, count, commitment, priority):
    detail = (
        (
            f'<div class="mv-intel-review"><strong>{escape(priority["title"])}</strong>'
            f'<div class="mv-small">{escape(priority["detail"])}</div></div>'
        )
        if priority
        else ('<div class="mv-small">No material review items in the saved plan.</div>')
    )
    st.html(f"""
    <section class="mv-intel">
      <div class="mv-intel-top"><div class="mv-intel-title">Vault Intelligence</div>
      <div class="mv-intel-live">HOUSEHOLD PLAN · {escape(month)}</div></div>
      <div class="mv-intel-grid">
        <div class="mv-intel-stat"><div class="mv-small">Joint investment scheduled</div><strong>{escape(commitment)}</strong><div class="mv-small">From saved monthly plan</div></div>
        <div class="mv-intel-stat"><div class="mv-small">Monthly confirmations</div><strong>{done} / {count}</strong><div class="mv-track"><div style="width:{100 * done / max(count, 1):.2f}%;background:#52e3c2"></div></div></div>
      </div>{detail}
    </section>""")
