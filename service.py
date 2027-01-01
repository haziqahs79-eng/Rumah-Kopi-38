import io,json,math,struct,wave
from statistics import median,mean
import streamlit as st
from store import station_for,now,minutes,local_time

@st.cache_data
def tone():
    buf=io.BytesIO()
    with wave.open(buf,'wb') as f:
        f.setparams((1,2,16000,0,'NONE','NONE'))
        for hz in [660,880]:
            f.writeframes(b''.join(struct.pack('<h',int(7600*math.sin(i*math.pi*hz/8000)*math.sin(i*math.pi/4000))) for i in range(4000)))
    return buf.getvalue()

def alert(key,ids,message):
    prev=st.session_state.get(key)
    st.session_state[key]=ids
    if prev is not None and ids-prev:
        st.toast(message)
        if st.session_state.get('notify6'):st.audio(tone(),format='audio/wav',autoplay=True)

def waitlist(db,tables,hold):
    owner=st.session_state.booking_owner
    queue=db.waiting()
    mine=next(((i,t) for i,t in enumerate(queue,1) if t['owner']==owner),None)
    if hold:
        if st.session_state.pop('waiting6',False):
            st.toast("Your table is ready")
            if st.session_state.get('notify6'):st.audio(tone(),format='audio/wav',autoplay=True)
        if st.button('Continue to menu · '+hold['id'],key='accept_hold',type='primary'):
            st.session_state.service_type="Dine-in"
            st.session_state.next_nav="Menu"
            st.rerun()
        return
    if mine:
        i,t=mine
        st.info(f"Ticket {owner[:6].upper()} · Position {i} of {len(queue)} · Party of {t['size']} · {minutes(t['joined'],now()):.1f} min elapsed")
        st.caption("Keep this tab open. The first suitable table is held automatically. Smaller parties may receive smaller tables first.")
        if st.button("Leave queue"):
            db.release(owner)
            st.session_state.waiting6=False
            st.rerun()
        return True
    if st.session_state.get('waiting6'):
        st.warning("Your wait or hold ended. You can join again.")
        st.session_state.waiting6=False
    capacity=max((t['capacity'] for t in tables if t['status']=='Available'),default=0)
    if capacity<6:
        with st.expander(f"Waiting list · {len(queue)} parties",expanded=not capacity):
            size=st.selectbox('Seats needed',list(range(capacity+1,7)),key='waitSize')
            st.caption("Wait up to 60 min for a suitable table. Keep Tables open for your automatic hold. Switching to takeaway leaves the queue.")
            if st.button('Join waiting list',type='primary'):
                db.join(owner,size)
                st.session_state.service_type='Dine-in'
                st.session_state.waiting6=True
                st.session_state.pending_table=None
                st.rerun()

def feedback(db,oid):
    if st.session_state.get('rated'+oid):
        st.success("Thank you for rating your visit.")
        return
    with st.form('feedback'+oid):
        st.markdown("**How was your visit?**")
        st.caption("Optional • 1 = very poor, 5 = excellent. One response per order. Please leave out personal information.")
        rating=st.feedback('stars',key='stars'+oid)
        ease=st.radio('Ease of ordering',range(1,6),index=None,horizontal=True,key='ease'+oid)
        speed=st.radio('Speed of service',range(1,6),index=None,horizontal=True,key='speed'+oid)
        comment=st.text_input('What could we improve?',max_chars=240,key='msg'+oid)
        if st.form_submit_button('Send feedback'):
            if rating is None or not ease or not speed:st.warning("Choose all three ratings.")
            else:
                db.rate(oid,rating+1,ease,speed,comment)
                st.session_state['rated'+oid]=True
                st.rerun()

@st.fragment(run_every='4s')
def kitchen(db):
    if not st.session_state.staff:return
    orders=[o for o in db.orders(True)[::-1] if o['status'] in ('Accepted','Preparing')]
    alert('cook_ids',{o['id'] for o in orders},'New kitchen ticket')
    done=db.finished()
    st.caption('Accepted orders only · Complete each station to mark the whole order ready. Timers start at acceptance.')
    for col,station in zip(st.columns(2),('Food','Drinks')):
        with col:
            st.subheader(station)
            n=0
            for o in orders:
                oid=o['id']
                items=[i for i in json.loads(o['items']) if station_for(i)==station]
                if not items or (oid,station) in done:continue
                n+=1
                with st.container(border=True):
                    st.markdown(f"**#{oid[:8].upper()} · {o['table_id'] or 'Takeaway'}**")
                    st.caption(f"{minutes(o['accepted_at'],now()):.1f} min since acceptance")
                    for item in items:st.write(f"{item['qty']} × {item['name']}")
                    if o['note']:st.text(o['note'])
                    if o['status']=='Accepted' and st.button('Start prep',key="start"+station+oid):
                        db.advance(oid,"Preparing")
                        st.rerun()
                    if st.button(station+' complete',key=station+oid,type='primary'):
                        db.finish_station(oid,station)
                        st.rerun()
            if not n:st.caption('No outstanding tickets')

def extra(rows,reviews,prior,s):
    def avg(k):return f"{mean(r[k] for r in reviews):.2f} / 5" if reviews else '—'
    times=[minutes(r['accepted_at'],r['ready_at']) for r in rows if r['accepted_at'] and r['ready_at'] and r['status']!='Cancelled']
    prev=sum(prior['sales'])
    delta=(sum(s['sales'])-prev)/prev*100 if prev else None
    return [('Sales vs previous period',f'{delta:+.1f}%' if delta is not None else '—'),('Previous sales',prior['cards'][0][1]),('Previous orders',str(prior['n'])),('Median acceptance to ready',f'{median(times):.1f} min' if times else '—'),('Orders timed to ready',str(len(times))),('Feedback received',str(len(reviews))),('Overall rating',avg('rating')),('Ordering ease',avg('ease')),('Service speed',avg('speed'))]
