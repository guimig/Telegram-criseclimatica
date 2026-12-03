"""Offline contract tests for the compact transport and rollback."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from src.source import (DASHBOARD_KIND, NOTIFICATION_KIND, NOTIFICATION_FLAG, NOTIFICATION_MAX_BYTES,
                        SourceError, load_publication, validate_publication as real_validate, RISK_PUBLICATION_POLICY)
from tests.test_bot import publication, stamp, NOW


class NotificationTransportTests(unittest.TestCase):
    def payloads(self, compact=True):
        p=publication()
        d=deepcopy(p.dashboard)
        d['bordering_notice_context']={'checked_at':stamp(),'status':'available','notices':[]}
        projection={**d,'kind':NOTIFICATION_KIND,'source_kind':DASHBOARD_KIND,'schema_version':1,'fixture_mode':False}
        manifest={'schema_version':1,'generated_at':stamp(),'publication_at':stamp()}
        if compact:
            manifest[NOTIFICATION_FLAG]=True
        return {'latest.json':manifest,'notification_context.json':projection,'dashboard.json':d,
                'assessment_history.json':p.history}

    def load(self, data):
        def get(_, name, **kwargs):
            value=data[name]
            if isinstance(value,Exception):
                raise value
            return deepcopy(value)
        with patch('src.source.get_json',side_effect=get) as fetch, patch('src.source.validate_publication',side_effect=lambda d,h:real_validate(d,h,now=NOW)):
            result=load_publication(retries=1)
            return result,fetch.call_args_list

    def test_compact_reads_only_announced_product_and_same_history(self):
        data=self.payloads()
        result,calls=self.load(data)
        self.assertEqual(result.dashboard['risk_classification'],data['dashboard.json']['risk_classification'])
        self.assertEqual(result.dashboard['bordering_notice_context'],data['dashboard.json']['bordering_notice_context'])
        self.assertEqual([c.args[1] for c in calls],['latest.json','notification_context.json','assessment_history.json'])
        self.assertEqual(calls[1].kwargs['max_bytes'],NOTIFICATION_MAX_BYTES)

    def test_legacy_rollback_with_absent_flag(self):
        result,calls=self.load(self.payloads(False))
        self.assertEqual(result.dashboard['kind'],DASHBOARD_KIND)
        self.assertEqual([c.args[1] for c in calls],['latest.json','dashboard.json','assessment_history.json'])

    def test_announced_but_unavailable_context_never_falls_back(self):
        data=self.payloads()
        data['notification_context.json']=SourceError('HTTP 404')
        with patch('src.source.get_json',side_effect=lambda _,name,**kw: (_ for _ in ()).throw(data[name]) if isinstance(data[name],Exception) else data[name]) as fetch:
            with self.assertRaises(SourceError):load_publication(retries=1)
            self.assertEqual([c.args[1] for c in fetch.call_args_list],['latest.json','notification_context.json'])

    def test_refuses_mixed_manifest_history_and_invalid_compact_kind(self):
        data=self.payloads()
        data['latest.json'].update(generated_at=stamp(1),publication_at=stamp(1))
        with self.assertRaisesRegex(SourceError,'gerações diferentes'):self.load(data)
        data=self.payloads()
        data['assessment_history.json']['publication_at']=stamp(-1)
        with self.assertRaises(SourceError):self.load(data)
        data=self.payloads()
        data['notification_context.json']['kind']=DASHBOARD_KIND
        with self.assertRaises(SourceError):self.load(data)

    def test_published_risk_policy_is_checked_without_reclassifying(self):
        data=self.payloads()
        risk=data['notification_context.json']['risk_classification']
        risk['publication_policy']=dict(RISK_PUBLICATION_POLICY)
        if risk['level'] is not None:
            risk['basis']='numeric_attention'
            risk['reason']='Referência observada.'
            risk['candidates']=[{k:risk[k] for k in ('level','basis','reason','valid_until')}]
            risk['candidates'][0]['evidence']=[{'source':'Cemaden'}]
        result,_=self.load(data)
        self.assertEqual(result.dashboard['risk_classification']['level'],risk['level'])
        for policy in (None,{}, {**RISK_PUBLICATION_POLICY,'maximum_age_minutes':180},
                       {**RISK_PUBLICATION_POLICY,'version':True}):
            bad=deepcopy(data)
            bad['notification_context.json']['risk_classification']['publication_policy']=policy
            with self.assertRaisesRegex(SourceError,'Política'):self.load(bad)
        if risk['level'] is not None:
            bad=deepcopy(data)
            bad['notification_context.json']['risk_classification']['candidates'][0]['reason']='Outro fundamento'
            with self.assertRaisesRegex(SourceError,'evidência selecionada'):self.load(bad)

    def test_explicit_policy_rejects_missing_level_and_expired_candidate(self):
        data=self.payloads()
        risk=data['notification_context.json']['risk_classification']
        risk.update(publication_policy=dict(RISK_PUBLICATION_POLICY),basis='numeric_attention')
        risk['candidates']=[{**{k:risk[k] for k in ('level','basis','reason','valid_until')},'evidence':[{'source':'Cemaden'}]}]
        self.assertEqual(self.load(data)[0].dashboard['risk_classification']['level'],'amarelo')
        bad=deepcopy(data)
        del bad['notification_context.json']['risk_classification']['level']
        with self.assertRaises(SourceError):self.load(bad)
        bad=deepcopy(data)
        expired=bad['notification_context.json']['risk_classification']
        expired['valid_until']=expired['candidates'][0]['valid_until']=stamp(-1)
        with self.assertRaisesRegex(SourceError,'expirada'):self.load(bad)
        bad=deepcopy(data)
        extreme=bad['notification_context.json']['risk_classification']
        extreme['level']=extreme['candidates'][0]['level']='roxo'
        with self.assertRaisesRegex(SourceError,'Política'):self.load(bad)
        partial=deepcopy(data)
        indeterminate=partial['notification_context.json']['risk_classification']
        indeterminate.update(level=None,valid_until=None,candidates=[])
        partial['assessment_history.json']['episodes'][-1]['state']='partial'
        self.assertIsNone(self.load(partial)[0].dashboard['risk_classification']['level'])
        indeterminate['valid_until']=stamp(30)
        with self.assertRaisesRegex(SourceError,'indeterminada'):self.load(partial)

    def test_rejects_malformed_capability_and_context_contract(self):
        for key,value in [('source_kind','foreign'),('fixture_mode',True),('schema_version',2),('bordering_notice_context',{})]:
            data=self.payloads()
            data['notification_context.json'][key]=value
            with self.assertRaises(SourceError):self.load(data)
        for value in [1,'true',None,[]]:
            data=self.payloads()
            data['latest.json'][NOTIFICATION_FLAG]=value
            with self.assertRaises(SourceError):self.load(data)


if __name__=='__main__':unittest.main()
