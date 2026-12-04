import unittest, tempfile, sqlite3
from pathlib import Path
from datetime import datetime, timezone, timedelta
import pandas as pd
from engine import *

def config():
    c=json.loads(Path(__file__).with_name('sage_config.example.json').read_text()); stamp=datetime.now(timezone.utc).isoformat(); c.update(approved=True,target_company='TEST ONLY',customers={'Example':'TEST'},existing_jobs_as_of=stamp,held_jobs_as_of=stamp,hold_register_confirmed=True,allow_po_overwrite=True,sage_tax_defaults_confirmed=True); return c

def row(job='001R',**kw):
    r=dict(zip(SOURCE,[job,'04/12/2026','05/12/2026','Example','PO',1,0,0,0,0,'100.00','120.00'])); r.update(kw); return r

class Tests(unittest.TestCase):
    def test_mapping(self):
        o,e,a=convert(pd.DataFrame([row()]),TARGET,config()); self.assertEqual(o.iloc[0].CUSTOMERPONUMBER,'001R'); self.assertEqual(o.iloc[0].ITEMID,'S1'); self.assertEqual(o.iloc[0].QUANTITY,1); self.assertTrue(reconcile(o,a)['Balanced']); self.assertEqual(a.iloc[0].OriginalPO,'PO')
    def test_exclusions(self):
        c=config(); c['held_jobs']={'H':'Manual hold'}; c['existing_jobs']=['X']; o,e,a=convert(pd.DataFrame([row('H'),row('X'),row('D'),row('d'),row('OK')]),TARGET,c); self.assertEqual(list(a.Status),['Held','Rejected','Rejected','Rejected','Accepted']); self.assertTrue(reconcile(o,a)['Balanced'])
    def test_invalid_money(self):
        o,e,a=convert(pd.DataFrame([row(**{'Price Ex VAT':'bad'})]),TARGET,config()); self.assertFalse(reconcile(o,a)['Balanced'])
    def test_stale(self):
        c=config(); c['existing_jobs_as_of']=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(); self.assertRaises(ValueError,validate_config,c,TARGET)
    def test_po_approval(self):
        c=config(); c['allow_po_overwrite']=False; self.assertRaises(ValueError,validate_config,c,TARGET)
    def test_reserve(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'db'; reserve(p,'TEST',['001R'],'a','reviewer'); self.assertEqual(reserved_jobs(p,'TEST'),['001R']); self.assertRaises(sqlite3.IntegrityError,reserve,p,'TEST',['001r'],'b','reviewer')
    def test_csv(self):
        self.assertEqual(template_columns((','.join(TARGET)+'\n').encode(),'template.csv'),TARGET)
    def test_hold_policies(self):
        o,e,a=convert(pd.DataFrame([row(**{'Date Delivery':''}),row('ZERO',**{'Price Ex VAT':'0','Price Inc VAT':'0'})]),TARGET,config()); self.assertEqual(list(a.Status),['Held','Held'])
if __name__=='__main__': unittest.main()
