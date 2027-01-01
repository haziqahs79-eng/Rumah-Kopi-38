"""Coordinates in a 400 × 720 floor plan, measured from the supplied sketch."""
import base64
from collections import Counter
import streamlit as st

COLORS={"Available":"#96dfbe","Occupied":"#ffab89","Reserved":"#c7b4ff","Cleaning":"#95cafa","Yours":"#ffce75","Selected":"#66eecc"}
SYMBOL={"Available":"□","Occupied":"×","Reserved":"R","Cleaning":"C","Yours":"★","Selected":"✓"}
CSS="""
.st-key-cafe_map{position:relative!important;max-width:520px!important;margin:auto!important;gap:0!important;display:block!important;aspect-ratio:400/720!important;height:auto!important;min-height:0!important}
.st-key-cafe_map [data-testid="stVerticalBlock"]{gap:0!important}
.st-key-cafe_map [data-testid="stLayoutWrapper"]{display:contents!important}
.st-key-cafe_map{width:100%!important;padding:0!important;border:0!important;box-sizing:border-box!important;isolation:isolate}
.st-key-cafe_map [data-testid="stLayoutWrapper"]{position:static!important}
.st-key-cafe_map [class*="st-key-spot_"] button{clip-path:inset(0 round var(--curve) / 28.125%);border-radius:var(--curve) / 28.125%!important;outline:none!important;transition:none!important}
.st-key-cafe_map [class*="st-key-spot_"] button:enabled:focus-visible{box-shadow:inset 0 0 0 2px white!important}
.st-key-cafe_map [class*="st-key-spot_"]{position:absolute!important;z-index:3; margin:0!important}
.st-key-cafe_map [class*="st-key-spot_"] button{position:absolute!important;inset:0!important;width:100%!important;height:100%!important;min-height:0!important;padding:0!important;color:transparent!important;background:transparent!important;backdrop-filter:none!important;box-shadow:none!important;border:0!important;overflow:hidden;transform:none!important}
.st-key-cafe_map [class*="st-key-spot_"] button *{opacity:0}
.st-key-cafe_map [class*="st-key-spot_"] button:enabled:is(:hover,:focus-visible){background:#9fffd52e!important}
.st-key-cafe_map [class*="st-key-spot_"] :is(.stButton,[data-testid="stElementContainer"],[data-testid="stVerticalBlock"]){height:100%!important;width:100%!important}
.floorstats,.floorlegend,.timer38{display:flex;justify-content:center;gap:8px;flex-wrap:wrap;font-size:14px}
.floorstats span,.timer38{background:#33291fe6;border:1px solid #bf94654d;border-radius:15px;padding:10px 15px}
.floorstats b{color:#96dfbe;margin-right:6px}
.floorlegend{gap:6px 14px;font-weight:600;margin:8px auto}
.timer38{justify-content:space-between;align-items:center;font-variant-numeric:tabular-nums}
.timer38 b{font-size:19px;color:#ffce75}
"""

def draw(tables, owner=None, scanned='', book=None, selected=None):
    stats=[]
    for zone in ['Indoor','Outdoor']:
        group=[t for t in tables if t['zone']==zone]
        stats.append(f'<span><b>{sum(t["status"]=="Available" for t in group)}/{len(group)}</b>{zone} free</span>')
    states={t['id']:('Yours' if owner and owner==t['hold_owner'] else t['status']) for t in tables}
    if states.get(selected)=='Available':
        states[selected]='Selected'
    counts=Counter(states.values())
    legend=''.join(f'<span style="color:{c}">{SYMBOL[k]} {k} {counts[k]}</span>' for k,c in COLORS.items() if k not in ('Yours','Selected') or counts[k])
    st.markdown('<div class="floorstats">'+''.join(stats)+'</div><div class="floorlegend">'+legend+'</div>',unsafe_allow_html=True)
    svg=['''<svg xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="none" width="400" height="720" viewBox="0 0 400 720" font-family="Arial,sans-serif" text-anchor="middle" fill="#e6cfb6">
    <defs><pattern id="wood38" width="25" height="40" patternUnits="userSpaceOnUse"><rect width="25" height="40" fill="#2a211b"/><path d="M0 0V40M0 1H25" stroke="#392c22"/></pattern></defs>
    <rect x="4" y="4" width="392" height="555" rx="15" fill="url(#wood38)" stroke="#b18d65" stroke-width="2"/>
    <rect x="4" y="584" width="392" height="132" rx="13" fill="#202a24" stroke="#859a7b" stroke-width="2"/>
    <g fill="#46362a" stroke="#937558" stroke-width="1.5">
    <rect x="10" y="10" width="180" height="125" rx="10"/><rect x="201" y="10" width="89" height="32" rx="6"/><rect x="294" y="10" width="96" height="32" rx="6"/>
    <rect x="248" y="67" width="142" height="68" rx="6"/>
    <path d="M11 235H46V451H99V235H146V478H11Z"/><path d="M99 277H146M99 335H146M99 379H146M146 451H99M146 135V201H160V135"/>
    <path d="M235 362H395V369H235ZM235 466H370V469H235Z"/>
    </g>
    <g font-size="12" font-weight="bold" letter-spacing="1"><text x="100" y="74">KITCHEN</text><text x="246" y="30">WC</text><text x="342" y="30">WC</text>
    <text transform="translate(32 338) rotate(-90)">COUNTER TOP</text>
    <text x="122" y="259" font-size="10" letter-spacing="0">PICKUP</text><text x="122" y="360" font-size="10" letter-spacing="0">ORDER</text>
    <text x="82" y="166" fill="#f3c68c" letter-spacing="3">INDOOR</text><text x="91" y="645" fill="#c6dcb4" letter-spacing="3">OUTDOOR</text>
    <text x="296" y="546" fill="#f3c68c">↑ ENTRANCE</text></g>
    <path d="M272 558H318" stroke="#231914" stroke-width="5"/><path d="M272 559V513Q318 513 318 559" fill="none" stroke="#ac8a65"/>
    <path d="M88 658V710M182 590V710M288 590V710" stroke="#718365" stroke-dasharray="4 6"/>
    <g fill="#708a67"><circle cx="45" cy="606" r="8"/><circle cx="54" cy="611" r="6"/><circle cx="135" cy="686" r="9"/><circle cx="145" cy="681" r="6"/></g>''']
    css=CSS
    last=st.session_state.get("old_statuses6",{})
    st.session_state.old_statuses6=states.copy()

    for t in tables:
        tid=t['id']
        x,y=t['x'],t['y']
        state=states[tid]
        color=COLORS[state]
        if tid in last and state!=last[tid]:
            css+=f".st-key-spot_{tid} button{{animation:tableChange6 1s ease 2!important}}"

        cap=t['capacity']
        kind=t['shape']
        w=84 if kind=='bar' else 60 if cap>=4 else 50
        h=32
        css+=f'.st-key-cafe_map .st-key-spot_{tid}{{left:{(x-w/2)/4}%;top:{(y-h/2)/7.2}%;width:{w/4}%!important;height:{h/7.2}%!important;--curve:{900/w}%}}'
        svg.append(f'<g transform="translate({x} {y})" fill="{color}">')
        if state=="Selected":
            color="#102b22"
        if scanned==tid and state!="Selected":
            svg.append(f'<rect x="{-w/2}" y="-16" width="{w}" height="32" fill="none" stroke="#ffe291" stroke-width="2" stroke-dasharray="3 2" rx="12"/>')
        def seat(a,b,width=12,height=5):
            svg.append(f'<rect x="{a-width/2}" y="{b-height/2}" width="{width}" height="{height}" rx="2" opacity=".7"/>')
        if kind=='bar':
            for a in [-23,0,23]:seat(a,21 if tid=='T09' else -21)
        elif kind=='sofa':
            side=1 if tid=='T04' else -1
            seat(0,side*21,52,7)
            for a in [-15,15]:seat(a,-side*21)
        else:
            if cap in (1,2,6):seat(w/2+5,0,5,13)
            if cap in (2,6):seat(-w/2-5,0,5,13)
            if cap>=4:
                for a in (-12,12):
                    for b in (-21,21):seat(a,b)
        fill_color = COLORS[state] if state == "Selected" else "#211d19"
        svg.append(f'<rect x="{-w/2}" y="-16" width="{w}" height="{h}" rx="9" fill="{fill_color}" stroke="{color}" stroke-width="1.6"/><rect x="{-w/2}" y="-16" width="{w}" height="{h}" rx="9" opacity=".13"/><text fill="{color}" y="-1" font-weight="bold" font-size="13">{tid} {SYMBOL[state]}</text><text fill="{color}" y="11" font-size="11">{cap} {"seat" if cap==1 else "seats"}</text></g>')
    with st.container(key='cafe_map'):
        data=base64.b64encode(("".join(svg)+"</svg>").encode()).decode()
        # One sizing context for the SVG and keyboard-accessible tabletop buttons.
        css+=f'.st-key-cafe_map{{background:url("data:image/svg+xml;base64,{data}") center/100% 100% no-repeat!important}}'
        st.markdown(f'<style>{css}</style>',unsafe_allow_html=True)
        if book:
            for t in tables:
                tid=t['id']
                state=states[tid]
                with st.container(key='spot_'+tid):
                    label=f'{tid} · {t["capacity"]} seats · {state}'
                    st.button(label,key='select_table_'+tid,disabled=state not in ('Available','Yours','Selected'),width='stretch',on_click=book,args=(tid,))
