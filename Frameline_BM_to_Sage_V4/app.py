import io, json, hashlib, zipfile, sqlite3
from pathlib import Path
import pandas as pd
import streamlit as st
from engine import *
ROOT=Path(__file__).resolve().parent
DB=ROOT/'private'/'reservations.sqlite3'
st.set_page_config(page_title='Frameline | Finance V4',layout='wide')
st.title('Frameline | BM-to-Sage V4')
st.caption('Local file preparation only. No automatic Sage posting.')
source=st.file_uploader('1. Evonet SageExport CSV',type=['csv'])
template=st.file_uploader('2. Approved Sage Order Entry template',type=['csv','xls','xlsx'])
try:
    cfg=json.loads((ROOT/'private'/'sage_config.json').read_text(encoding='utf-8'))
except Exception as e:
    st.warning('Administrator setup required: copy the example configuration to private/sage_config.json and complete approved values.'); st.stop()
if not source or not template: st.stop()
try:
    raw=source.getvalue(); tr=template.getvalue(); cols=template_columns(tr,template.name); validate_config(cfg,cols)
    df=read_source(raw); DB.parent.mkdir(exist_ok=True)
    fingerprint=hashlib.sha256(raw+tr+json.dumps(cfg,sort_keys=True).encode()).hexdigest()
    if st.session_state.get('fingerprint')!=fingerprint:
        st.session_state.pop('package',None); st.session_state['fingerprint']=fingerprint
    if st.session_state.get('package'):
        st.success('Batch reserved. Download the approved package once and check Sage before any retry.')
        st.download_button('Download approved batch',st.session_state['package'],'Frameline_approved.zip','application/zip'); st.stop()
    out,exc,audit=convert(df,cols,cfg,reserved_jobs(DB,cfg['target_company'])); summary=reconcile(out,audit)
    a,b,c,d=st.columns(4)
    for box,name in zip([a,b,c,d],['Source rows','Accepted','Held','Rejected']): box.metric(name,summary[name])
    st.subheader('Reconciliation'); st.dataframe(pd.DataFrame([{'Control':k,'Value':str(v)} for k,v in summary.items()]),hide_index=True)
    st.subheader('Import preview'); st.dataframe(out,hide_index=True)
    st.subheader('Exceptions'); st.dataframe(exc,hide_index=True)
    st.download_button('Download exceptions',exc.to_csv(index=False),'Exceptions.csv','text/csv')
    st.download_button('Download reconciliation',audit.to_csv(index=False),'Reconciliation.csv','text/csv')
    st.warning('VAT and gross output values are expected values, not verified Sage posting results. Confirm target company, item, tax and customer settings independently.')
    reviewer=st.text_input('Finance reviewer name (local audit label, not authentication)')
    confirm=st.checkbox('I reviewed the exceptions, reconciliation, approved target company and current Sage/hold snapshots. I understand this reserves jobs and does not post to Sage.')
    if st.button('Approve and reserve batch',disabled=not(confirm and reviewer.strip() and summary['Balanced'] and len(out))):
        validate_config(cfg,cols)
        batch=fingerprint
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('Sage_Import.csv',out.to_csv(index=False,lineterminator='\r\n'))
            z.writestr('Exceptions.csv',exc.to_csv(index=False))
            z.writestr('Reconciliation.csv',audit.to_csv(index=False))
            z.writestr('Summary.json',json.dumps(summary,default=str,indent=2))
            z.writestr('Manifest.json',json.dumps({'batch':batch,'company':cfg['target_company'],'reviewer':reviewer,'created':datetime.now(timezone.utc).isoformat(),'status':'reserved_not_posted'},indent=2))
        reserve(DB,cfg['target_company'],out[cfg['job_field']],batch,reviewer)
        st.session_state['package']=buffer.getvalue(); st.rerun()
except sqlite3.IntegrityError:
    st.error('A job was already reserved. No new batch released. Refresh and review.')
except Exception as e:
    st.error(f'Import blocked: {e}')
