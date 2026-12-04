"""Pure validation and conversion; no Sage connection."""
import csv, io, re, json, hashlib, sqlite3
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import pandas as pd

PRODUCTS = ['W','D','FD','CD','PATIO']
SOURCE = ['JobNumber','Date Order','Date Delivery','Customer Name','Reference',*PRODUCTS,'Price Ex VAT','Price Inc VAT']
TARGET = ['DONOTIMPORT','TRANSACTIONTYPE','DATE','CUSTOMER_ID','DATEDUE','EXCHRATEDATE','STATE','CUSTOMERPONUMBER','LINE','ITEMID','QUANTITY','UNIT','PRICE']
CENT = Decimal('0.01')
def key(v): return str(v).strip().upper()
def money(v):
    d=Decimal(str(v).strip())
    if not d.is_finite() or d != d.quantize(CENT): raise ValueError('Invalid monetary precision')
    return d

def read_source(raw):
    rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig')),strict=True))
    if not rows: raise ValueError('Empty source')
    cols=[x.strip() for x in rows[0]]
    if len(cols)!=len(set(cols)) or not set(SOURCE)<=set(cols): raise ValueError('Missing or duplicate source headers')
    if any(len(r)!=len(cols) for r in rows[1:]): raise ValueError('Malformed CSV row')
    return pd.DataFrame(rows[1:],columns=cols)

def template_columns(raw,name):
    if name.lower().endswith('.csv'):
        sheets=[list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))]
    else:
        book=pd.ExcelFile(io.BytesIO(raw)); sheets=[pd.read_excel(book,sheet_name=s,header=None,dtype=str).fillna('').values.tolist() for s in book.sheet_names]
    matches=[]
    for sheet in sheets:
        for row in sheet:
            cols=[str(x).strip() for x in row]
            while cols and not cols[-1]: cols.pop()
            if set(TARGET)<=set(cols) and all(cols) and len(cols)==len(set(cols)): matches.append(cols)
    if len(matches)!=1: raise ValueError('Expected exactly one Order Entry header')
    return matches[0]

def validate_config(c,cols,now=None):
    now=now or datetime.now(timezone.utc)
    if c.get('approved') is not True or c.get('target_platform')!='Sage Intacct' or not str(c.get('target_company','')).strip(): raise ValueError('Approved Intacct target company required; Sage 50 compatibility not established')
    if not isinstance(c.get('customers'),dict) or not c['customers']: raise ValueError('Approved customer mappings required')
    names=[key(x) for x in c['customers']]
    if len(names)!=len(set(names)) or any(not key(x) for x in c['customers'].values()): raise ValueError('Ambiguous or empty customer mapping')
    stamp=datetime.fromisoformat(c['existing_jobs_as_of'].replace('Z','+00:00'))
    if stamp.tzinfo is None or not 0<=(now-stamp).total_seconds()<=86400: raise ValueError('Sage job snapshot must be timezone-aware and no more than 24 hours old')
    if not isinstance(c.get('existing_jobs'),list) or any(not isinstance(x,str) or not key(x) for x in c['existing_jobs']): raise ValueError('Existing jobs must be a list of text identifiers')
    if not isinstance(c.get('held_jobs'),dict) or any(not str(v).strip() for v in c['held_jobs'].values()) or c.get('hold_register_confirmed') is not True: raise ValueError('Confirmed hold register with reasons required')
    hs=datetime.fromisoformat(c['held_jobs_as_of'].replace('Z','+00:00'))
    if hs.tzinfo is None or not 0<=(now-hs).total_seconds()<=86400: raise ValueError('Hold register is stale')
    if c.get('item_id')!='S1' or c.get('state') not in ['Pending','Draft'] or not c.get('unit') or not c.get('transaction_type'): raise ValueError('Approved S1, unit, transaction type and Draft/Pending state required')
    j=c.get('job_field'); t=c.get('tax_field','')
    if j not in cols or j in set(TARGET)-{'CUSTOMERPONUMBER'}: raise ValueError('Invalid job field')
    if j=='CUSTOMERPONUMBER' and c.get('allow_po_overwrite') is not True: raise ValueError('Explicit approval required to use PO field for job number')
    if t and (t not in cols or t in set(TARGET)|{j} or not c.get('tax_code')): raise ValueError('Invalid tax mapping')
    if not t and c.get('sage_tax_defaults_confirmed') is not True: raise ValueError('Confirm Sage tax defaults or configure tax field')
    rate=Decimal(str(c['vat_rate']))
    if not rate.is_finite() or not 0<=rate<=1: raise ValueError('Invalid VAT rate')
    if c.get('missing_delivery_policy') not in ['hold','order_date'] or c.get('zero_value_policy') not in ['hold','allow']: raise ValueError('Approve missing date and zero value policies')
    re.compile(c['job_pattern'])

def convert(df,cols,c,reserved=()):
    validate_config(c,cols)
    jobs=[key(v) for v in df.JobNumber]; counts=Counter(jobs)
    existing={key(v) for v in c['existing_jobs']}|{key(v) for v in reserved}
    held={key(k):str(v) for k,v in c['held_jobs'].items()}; customers={key(k):str(v).strip() for k,v in c['customers'].items()}
    output=[]; audit=[]; exceptions=[]
    for i,(_,r) in enumerate(df.iterrows(),2):
        j=str(r.JobNumber).strip(); k=key(j); reject=[]; hold=[]; notes=[]
        cust=customers.get(key(r['Customer Name']),'')
        if not re.fullmatch(c['job_pattern'],j) or not k.strip('0'): reject.append('Invalid job number')
        if counts[k]>1: reject.append('Duplicate source job')
        if k in existing: reject.append('Already in Sage or locally reserved')
        if k in held: hold.append('Operational hold: '+held[k])
        if not cust: hold.append('Unmapped customer')
        vals={}
        for name,col in [('net','Price Ex VAT'),('gross','Price Inc VAT')]:
            try: vals[name]=money(r[col])
            except Exception: vals[name]=None; reject.append('Invalid '+name+' amount')
        net,gross=vals['net'],vals['gross']; vat=gross-net if net is not None and gross is not None else None
        if net is not None and gross is not None:
            if net<0 or gross<0: reject.append('Negative amount not supported')
            if net==0 and c['zero_value_policy']=='hold': hold.append('Zero value review')
            expected=(net*Decimal(str(c['vat_rate']))).quantize(CENT,rounding=ROUND_HALF_UP)
            if vat!=expected: reject.append('VAT mismatch')
        od=dd=None
        try: od=datetime.strptime(str(r['Date Order']).strip(),'%d/%m/%Y')
        except ValueError: reject.append('Invalid order date')
        delivery=str(r['Date Delivery']).strip()
        if not delivery:
            if c['missing_delivery_policy']=='order_date' and od: dd=od; notes.append('Due date defaulted to order date')
            else: hold.append('Missing delivery date')
        else:
            try: dd=datetime.strptime(delivery,'%d/%m/%Y')
            except ValueError: reject.append('Invalid delivery date')
        if od and dd and dd<od: hold.append('Delivery before order date')
        for p in PRODUCTS:
            try:
                q=Decimal(str(r[p])); assert q.is_finite() and q>=0 and q==q.to_integral_value()
            except Exception: reject.append('Invalid product quantity '+p)
        status='Rejected' if reject else 'Held' if hold else 'Accepted'; reasons='; '.join(reject+hold)
        if status=='Accepted':
            v=dict.fromkeys(cols,''); v.update(DATE=od.strftime('%d/%m/%Y'),DATEDUE=dd.strftime('%d/%m/%Y'),CUSTOMER_ID=cust,TRANSACTIONTYPE=c['transaction_type'],STATE=c['state'],CUSTOMERPONUMBER=str(r['Reference']).strip(),LINE=1,ITEMID='S1',QUANTITY=1,UNIT=c['unit'],PRICE=f'{net:.2f}')
            v[c['job_field']]=j
            if c.get('tax_field'): v[c['tax_field']]=c['tax_code']
            output.append(v)
        else: exceptions.append(dict(SourceRow=i,JobNumber=j,Status=status,Reason=reasons))
        audit.append(dict(SourceRow=i,JobNumber=j,Customer=str(r['Customer Name']),CustomerID=cust,OriginalPO=str(r['Reference']),Status=status,Reason=reasons,Notes='; '.join(notes),SourceNet=net,SourceVAT=vat,SourceGross=gross,ImportNet=net if status=='Accepted' else Decimal(0),ExpectedImportVAT=vat if status=='Accepted' else Decimal(0),ExpectedImportGross=gross if status=='Accepted' else Decimal(0)))
    return pd.DataFrame(output,columns=cols),pd.DataFrame(exceptions,columns=['SourceRow','JobNumber','Status','Reason']),pd.DataFrame(audit,columns=['SourceRow','JobNumber','Customer','CustomerID','OriginalPO','Status','Reason','Notes','SourceNet','SourceVAT','SourceGross','ImportNet','ExpectedImportVAT','ExpectedImportGross'])

def reconcile(out,audit):
    result={}; accepted=audit[audit.Status=='Accepted']; excluded=audit[audit.Status!='Accepted']
    result['Source rows']=len(audit); result['Accepted']=len(accepted); result['Held']=int((audit.Status=='Held').sum()); result['Rejected']=int((audit.Status=='Rejected').sum()); result['Import lines']=len(out)
    result['Unknown monetary rows']=int(audit[['SourceNet','SourceGross']].isna().any(axis=1).sum())
    def total(s): return sum((v for v in s if pd.notna(v)),Decimal(0))
    for label,source,target in [('Net','SourceNet','ImportNet'),('VAT','SourceVAT','ExpectedImportVAT'),('Gross','SourceGross','ExpectedImportGross')]:
        a=total(audit[source]); b=total(accepted[source]); e=total(excluded[source]); t=total(audit[target]); result[f'Source {label}']=a; result[f'Accepted {label}']=b; result[f'Excluded {label}']=e; result[f'Expected import {label}']=t; result[f'{label} variance']=a-e-t
    result['Actual output net']=sum((money(v) for v in out.PRICE),Decimal(0))
    result['Balanced']=bool(result['Unknown monetary rows']==0 and len(out)==len(accepted) and result['Source rows']==result['Accepted']+result['Held']+result['Rejected'] and all(result[f'{x} variance']==0 for x in ['Net','VAT','Gross']) and result['Actual output net']==result['Expected import Net'])
    return result

def connect(path):
    db=sqlite3.connect(path,timeout=15); db.execute('CREATE TABLE IF NOT EXISTS reservations (company TEXT, job TEXT, batch TEXT, created TEXT, reviewer TEXT, PRIMARY KEY(company,job))'); return db

def reserved_jobs(path,company):
    with connect(path) as db: return [r[0] for r in db.execute('SELECT job FROM reservations WHERE company=?',(key(company),))]

def reserve(path,company,jobs,batch,reviewer):
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        db.executemany('INSERT INTO reservations VALUES (?,?,?,?,?)',[(key(company),key(j),batch,datetime.now(timezone.utc).isoformat(),reviewer) for j in jobs])
