import streamlit as st
import pandas as pd
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from pathlib import Path
import json
from io import BytesIO

ROOT = Path(__file__).resolve().parent
REQUIRED = {'DATE','CUSTOMER_ID','ITEMID','QUANTITY','PRICE','TRANSACTIONTYPE','LINE','DATEDUE','STATE','UNIT','CUSTOMERPONUMBER'}
PRODUCTS = ['W','D','FD','CD','PATIO']

def template_columns(f):
    if f.name.lower().endswith('.csv'):
        sheets = [pd.read_csv(f, header=None, dtype=str, keep_default_na=False)]
    else:
        book = pd.ExcelFile(f)
        sheets = [pd.read_excel(book, sheet_name=s, header=None, dtype=str).fillna('') for s in book.sheet_names]
    matches = []
    for sheet in sheets:
        for _, row in sheet.iterrows():
            cols = [str(x).strip() for x in row]
            while cols and not cols[-1]: cols.pop()
            if REQUIRED.issubset(cols) and all(cols) and len(cols)==len(set(cols)): matches.append(cols)
    if len(matches)!=1: raise ValueError('Expected exactly one valid Order Entry template header.')
    return matches[0]

def money(x):
    v=Decimal(str(x).strip())
    if not v.is_finite() or v!=v.quantize(Decimal('.01')): raise ValueError('Invalid currency amount')
    return v

def convert(n, cols, cfg):
    required={'JobNumber','Customer Name','Date Order','Date Delivery','Reference','Price Ex VAT','Price Inc VAT',*PRODUCTS}
    if not required.issubset(n): raise ValueError('Missing BM fields: '+', '.join(sorted(required-set(n))))
    n=n.fillna('').astype(str).apply(lambda s:s.str.strip())
    n['JobNumber']=n.JobNumber.map(lambda x:x.lstrip('0') or '0' if x.isdigit() else x)
    dup=set(n.loc[n.JobNumber.duplicated(False),'JobNumber'])
    existing={str(x).strip().lstrip('0') or '0' for x in cfg['existing_jobs']}
    ids={str(k).strip().upper():str(v).strip() for k,v in cfg['customers'].items()}
    jobcol=cfg['job_field']; taxcol=cfg.get('tax_field','')
    if jobcol not in cols or jobcol in REQUIRED-{'CUSTOMERPONUMBER'} or jobcol in {'DONOTIMPORT','EXCHRATEDATE'}: raise ValueError('Invalid approved job reference field')
    if taxcol and (taxcol not in cols or taxcol in REQUIRED or taxcol in {jobcol,'DONOTIMPORT','EXCHRATEDATE'} or not cfg.get('tax_code')): raise ValueError('Invalid tax configuration')
    out=[]; held=[]; audit=[]
    for _,r in n.iterrows():
        j=r.JobNumber; reasons=[]; cust=ids.get(r['Customer Name'].upper(),'')
        if not j.isdigit() or j=='0' or j in dup: reasons.append('Invalid or repeated job number')
        if j in existing: reasons.append('Already present in Sage')
        if not cust: reasons.append('Customer ID not approved')
        try:
            od=datetime.strptime(r['Date Order'],'%d/%m/%Y'); dd=datetime.strptime(r['Date Delivery'],'%d/%m/%Y')
            net=money(r['Price Ex VAT']); gross=money(r['Price Inc VAT'])
            vat=(net*Decimal('.20')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            if net<=0 or gross!=net+vat: reasons.append('Non-positive net or VAT mismatch')
            if dd<od: reasons.append('Delivery before order date')
        except Exception: reasons.append('Invalid date or currency')
        for k in PRODUCTS:
            try:
                q=Decimal(r[k]);
                if not q.is_finite() or q<0 or q!=int(q): raise ValueError()
            except Exception: reasons.append('Invalid quantity: '+k)
        if reasons: held.append({'JobNumber':j,'Customer':r['Customer Name'],'Reason':'; '.join(reasons)}); continue
        v=dict.fromkeys(cols,''); v.update(DATE=od.strftime('%d/%m/%Y'),DATEDUE=dd.strftime('%d/%m/%Y'),CUSTOMER_ID=cust,TRANSACTIONTYPE=cfg['transaction_type'],STATE=cfg['state'],CUSTOMERPONUMBER=r['Reference'],LINE=1,ITEMID=cfg['item_id'],QUANTITY=1,UNIT=cfg['unit'],PRICE=format(net,'.2f'))
        v[jobcol]=j
        if taxcol: v[taxcol]=cfg['tax_code']
        out.append(v); audit.append({'JobNumber':j,'Customer ID':cust,'Original customer PO':r['Reference'],'Net':str(net),'VAT':str(vat),'Gross':str(gross)})
    return pd.DataFrame(out,columns=cols),pd.DataFrame(held,columns=['JobNumber','Customer','Reason']),pd.DataFrame(audit,columns=['JobNumber','Customer ID','Original customer PO','Net','VAT','Gross'])

def main():
    st.set_page_config(page_title='Frameline | Finance',page_icon='📋',layout='wide')
    st.title('Frameline | BM-to-Sage V3')
    st.caption('Two uploads. One S1 line per order. No automatic Sage posting.')
    a,b=st.columns(2)
    with a: source=st.file_uploader('1. Business Micros SageExport',type=['csv'])
    with b: template=st.file_uploader('2. Sage Order Entry template',type=['xls','xlsx','csv'])
    try:
        cfg=json.loads((ROOT/'sage_config.json').read_text())
        if not cfg.get('approved') or not cfg.get('customers') or not isinstance(cfg.get('existing_jobs'),list) or not all(str(cfg.get(k,'')).strip() for k in ['item_id','unit','transaction_type','state','job_field']): raise ValueError('Supervisor configuration incomplete')
        if cfg['item_id']!='S1': raise ValueError('Approved S1 item required')
        stamp=datetime.fromisoformat(cfg['existing_jobs_as_of']); age=(datetime.now(timezone.utc)-stamp).total_seconds()
        if not 0<=age<=86400: raise ValueError('Existing Sage order reference is older than 24 hours or invalid')
    except Exception as e:
        st.warning(f'Administrator setup required: {e}. No import file can be generated until approved mappings and current Sage order references are configured.'); st.stop()
    if not source or not template: st.stop()
    try:
        cols=template_columns(template)
        n=pd.read_csv(source,dtype=str,encoding='utf-8-sig',keep_default_na=False); n.columns=n.columns.str.strip()
        result,held,audit=convert(n,cols,cfg)
        a,b,c=st.columns(3); a.metric('Source orders',len(n)); b.metric('Ready',len(result)); c.metric('Held',len(held))
        for k in ['Net','VAT','Gross']: st.write(f'{k}: £{sum((Decimal(x) for x in audit[k]),Decimal(0)):,.2f}')
        st.dataframe(result,hide_index=True)
        if len(held): st.warning('Held orders are excluded.'); st.dataframe(held,hide_index=True)
        confirm=st.checkbox('I confirmed the target test company, current duplicate reference, and approved S1 settings. Refresh duplicate references after each import.')
        st.download_button('Download Sage_Import.csv',result.to_csv(index=False,lineterminator='\r\n').encode('utf-8'),'Sage_Import.csv','text/csv',disabled=result.empty or not confirm)
        st.download_button('Download exceptions CSV',held.to_csv(index=False),'Exceptions.csv','text/csv')
        st.download_button('Download reconciliation CSV',audit.to_csv(index=False),'Reconciliation.csv','text/csv')
    except Exception as e: st.error(f'Unable to generate: {e}')

if __name__=='__main__': main()
