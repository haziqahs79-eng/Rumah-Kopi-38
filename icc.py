"""Matched-window field analysis from the original NOVA workbook."""
from statistics import median
from datetime import datetime
from pathlib import Path
import io,zipfile
from openpyxl import load_workbook
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
import streamlit as st

def span(t1,t2):
    if isinstance(t1,datetime) and isinstance(t2,datetime) and t2>=t1:
        return (t2-t1).total_seconds()/60

def analyze(data):
    with zipfile.ZipFile(data) as z:
        if sum(x.file_size for x in z.infolist())>10000000:raise ValueError()
    wb=load_workbook(data,read_only=True,data_only=True,keep_links=False)
    orders=list(wb['Order Log'].iter_rows(min_row=5,max_row=204,max_col=12,values_only=True))
    windows=list(wb['Window Log'].iter_rows(min_row=5,max_row=64,max_col=10,values_only=True))
    wb.close()
    def stats(phase,channel=None):
        rows=[r for r in orders if r[0]==phase and r[3]=='Ordered' and (not channel or r[4]==channel)]
        times=lambda i,j:[v for r in rows if (v:=span(r[i],r[j])) is not None]
        def mid(i,j):
            a=times(i,j)
            return round(median(a),2) if a else None
        win=[r for r in windows if not channel and r[0]==phase]
        pairs=[r for r in win if all(isinstance(v,(int,float)) for v in r[6:8]) and 0<=r[7]<=r[6]]
        arrived=sum(r[6] for r in pairs)
        valid=[r for r in win if span(r[2],r[3]) and isinstance(r[8],(int,float)) and r[8]>=0]
        mins=sum(span(r[2],r[3]) for r in valid)
        return [len(times(5,7)),mid(5,7),mid(5,6),mid(6,7),mid(7,9),len(times(7,9)),
                sum(r[11]=='Yes' for r in rows) if any(r[11] in ('Yes','No') for r in rows) else None,
                arrived if pairs else None,round(100*sum(r[7] for r in pairs)/arrived,2) if arrived else None,
                round(sum(r[8] for r in valid)*60/mins,2) if mins else None]
    values=[stats('Baseline'),stats('Pilot'),stats('Pilot','Counter'),stats('Pilot','QR')]
    names=['Timed orders (n)','Arrival to acceptance (min)','Arrival to start (min)','Start to acceptance (min)','Acceptance to first drink (min)','Drink pairs (n)','Recorded corrections','Arriving parties','Left before acceptance (%)','Accepted parties / hour']
    return [[name]+[col[i] for col in values] for i,name in enumerate(names)]

labels=['Indicator','Baseline','Pilot','Counter pilot','QR pilot']
def pdf(rows):
    f=io.BytesIO();c=canvas.Canvas(f,pagesize=(850,600))
    c.setFillColor(HexColor('#192738'));c.rect(0,505,850,95,fill=1,stroke=0)
    c.setFillColorRGB(1,1,1);c.setFont('Helvetica-Bold',21);c.drawString(28,549,'NOVA   /   Rumah Kopi 38     ·     ICC field comparison')
    c.setFont('Helvetica',11);c.drawString(28,525,'Observer workbook   /   Median times in minutes   /   Whole-window rates')
    for i,row in enumerate([labels]+rows):
        y=472-i*36
        c.setFillColor(HexColor('#d9f2ea' if i==2 else '#edf2f6' if i%2==0 else '#ffffff'));c.rect(24,y-9,802,31,stroke=0,fill=1)
        c.setFillColor(HexColor('#142a36'));c.setFont('Helvetica-Bold' if i in (0,2) else 'Helvetica',12)
        c.drawString(34,y,row[0])
        for j,v in enumerate(row[1:]):c.drawRightString(410+j*133,y,str(v) if v!=None else '—')
    c.setFont('Helvetica',11)
    c.drawString(30,68,'Missing or inapplicable measurements appear as dashes. Compare similar shifts, seating availability and staffing.')
    c.drawString(30,48,'Pilot includes all channels. Only timed, completed pairs enter each median. Differences alone do not establish cause.')
    c.save();return f.getvalue()

def view():
    with st.expander('Before & after · ICC observation workbook'):
        st.caption('Use matched baseline and pilot windows. Record the first order per party and leave missing times blank. Use Excel date/time cells in MYT. Upload stays in this session.')
        st.download_button("Download blank field sheet",Path(__file__).with_name("NOVA_Field_Sheet.xlsx").read_bytes(),"NOVA_Field_Sheet.xlsx")
        upload=st.file_uploader("Completed field sheet",type=['xlsx'])
        if not upload:return
        try:rows=analyze(io.BytesIO(upload.getvalue()))
        except Exception:
            st.error("Check the template, sheet names and workbook size.");return
        baseline,pilot=rows[1][1:3]
        if baseline and pilot!=None:
            st.metric("Median arrival-to-acceptance reduction",f"{100*(baseline-pilot)/baseline:.1f}%")
            st.bar_chart({'Minutes':[baseline,pilot]},x_label='0 = Baseline  ·  1 = Pilot')
        else:st.info("Enter arrival and acceptance dates and times in both phases to calculate improvement.")
        st.dataframe([{k:('—' if v is None else str(v)) for k,v in zip(labels,r)} for r in rows],hide_index=True)
        st.download_button("Download ICC comparison PDF",pdf(rows),"NOVA_ICC.pdf",mime="application/pdf")
