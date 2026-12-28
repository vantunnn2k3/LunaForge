from reset_parser import *
import unittest
NOW='2026-12-26T17:30:00+07:00'; OBS='2026-12-26T10:30:00Z'; EPOCH=int(parse_time(NOW).timestamp()); B='codex'; A='mock-agent2'
def row(d=10080,u=14,r=EPOCH+86400): return {'windowDurationMins':d,'usedPercent':u,'resetsAt':r}
def bucket(primary=None,secondary=None,b=B):return {'limitId':b,'primary':primary,'secondary':secondary}
def server(b=None,**k):return {'rateLimits':b if b is not None else bucket(row()),'ordinaryUsageAllowed':True,**k}
def S(r=None,**k):return normalize_server(r or server(),**({'account':A,'limit_id':B,'observed_at':OBS,'now':NOW,'verified':True}|k))
def W(r=None,**k):return S(r,**k)['windows'].get('weekly',{})
def U(raw='Resets in 7d 0h',**k):return normalize_ui(**({'account':A,'limit_id':B,'window_minutes':10080,'remaining_percent':100,'raw':raw,'observed_at':OBS,'now':NOW,'verified':True}|k))['windows'].get('weekly',{})
class ParserTests(unittest.TestCase):
    def test_primary_weekly(self):self.assertEqual(W()['remaining_percent'],86)
    def test_secondary_weekly(self):self.assertEqual(W(server(bucket(row(300,4,EPOCH+7200),row())))['slot'],'secondary')
    def test_weekly_only_no_short(self):self.assertEqual(set(S()['windows']),{'weekly'})
    def test_daily_and_weekly(self):self.assertEqual(set(S(server(bucket(row(1440,15,EPOCH+7200),row())))['windows']),{'daily','weekly'})
    def test_utc_ict(self):self.assertEqual(W()['exact_reset_ict'],'2026-12-27T17:30:00+07:00');self.assertEqual(W()['exact_reset_utc'],'2026-12-27T10:30:00+00:00')
    def test_equiv_observed(self):self.assertEqual(W(observed_at=NOW),W())
    def test_map_wins_no_double_count(self):self.assertEqual(W(server(bucket(row(u=99)),rateLimitsByLimitId={B:bucket(row(u=20))}))['remaining_percent'],80)
    def test_absent_map_fallback(self):self.assertEqual(S(server(rateLimitsByLimitId=None))['selected_from'],'rateLimits')
    def test_missing_id(self):self.assertEqual(S(server(bucket(row(),b=None)))['reason'],'MISSING_OR_MISMATCHED_BUCKET')
    def test_wrong_group(self):self.assertEqual(S(server(bucket(row(),b='other')))['state'],'UNKNOWN')
    def test_map_wrong_group_no_fallback(self):self.assertEqual(S(server(rateLimitsByLimitId={'other':bucket(row(),b='other')}))['state'],'UNKNOWN')
    def test_ambiguous_duplicate_week(self):self.assertEqual(W(server(bucket(row(),row())))['reason'],'DUPLICATE_WINDOW')
    def test_ms_epoch(self):self.assertEqual(W(server(bucket(row(r=(EPOCH+86400)*1000))))['state'],'RECHECK')
    def test_seconds_overdue(self):self.assertEqual(W(server(bucket(row(r=EPOCH-1))))['reason'],'RESET_PASSED')
    def test_missing_reset(self):self.assertEqual(W(server(bucket(row(r=None))))['exact_reset_utc'],None)
    def test_string_reset(self):self.assertEqual(W(server(bucket(row(r=str(EPOCH+1)))))['state'],'UNKNOWN')
    def test_bool_reset(self):self.assertEqual(W(server(bucket(row(r=True))))['state'],'UNKNOWN')
    def test_far_future(self):self.assertEqual(W(server(bucket(row(r=EPOCH+9*86400))))['state'],'RECHECK')
    def test_percent_bounds(self):
        for x in [-1,101,10**1000,float('nan'),float('inf'),True,'14',14.5]:
            with self.subTest(x=x):self.assertIsNone(W(server(bucket(row(u=x))))['remaining_percent'])
    def test_wrong_unit(self):self.assertEqual(W(server(bucket(row()|{'unit':'tokens'})))['state'],'UNKNOWN')
    def test_no_supported_duration(self):self.assertEqual(S(server(bucket(row(d=123))))['reason'],'NO_SUPPORTED_WINDOWS')
    def test_wrong_account_verification(self):self.assertEqual(S(verified=False)['reason'],'UNVERIFIED_ACCOUNT_SOURCE_OR_BUCKET')
    def test_stale(self):self.assertEqual(S(observed_at='2026-12-26T09:59:59Z')['reason'],'STALE_MEASUREMENT')
    def test_naive_timestamp(self):self.assertEqual(S(observed_at='2026-12-26T10:30:00')['reason'],'INVALID_OBSERVED_AT')
    def test_future_observation(self):self.assertEqual(S(observed_at='2026-12-26T10:30:01Z')['reason'],'INVALID_OBSERVED_AT')
    def test_ui_raw_rounded_not_exact(self):
        x=U();self.assertEqual(x['state'],'ESTIMATE');self.assertIsNone(x['exact_reset_utc']);self.assertIsNone(x['rounding_error_bound']);self.assertEqual(x['resolution'],'hour');self.assertEqual(x['raw_display'],'Resets in 7d 0h')
    def test_invalid_ui_raw_is_not_retained(self):
        for raw in ('SYNTHETIC_PRIVATE_NOTE','Resets in 99d 0h','Resets in 5h 61m','Resets in '+'9'*65+'d'):
            x=U(raw);self.assertEqual(x['state'],'UNKNOWN');self.assertIsNone(x['raw_display']);self.assertIsNone(x['estimated_reset_utc'])
    def test_freshness_boundary_and_overflow(self):
        for x in (0,-1,True,10**20,604801):self.assertEqual(S(max_age_seconds=x)['reason'],'INVALID_FRESHNESS')
        self.assertEqual(W(max_age_seconds=604800)['state'],'SERVER')
        self.assertEqual(S(observed_at='2026-12-26T10:00:00Z',max_age_seconds=1800)['state'],'NORMALIZED')
        self.assertEqual(S(observed_at='2026-12-26T09:59:59Z',max_age_seconds=1800)['reason'],'STALE_MEASUREMENT')
    def test_stale_epoch_cannot_confirm_rollover(self):
        old=S(server(bucket(row(r=1))),observed_at='2026-12-26T10:29:59Z',now='2026-12-26T10:29:59Z');new=S(server(bucket(row(r=EPOCH+86400))));self.assertEqual(old['windows']['weekly']['reason'],'IMPLAUSIBLE_PAST_EPOCH');self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
        old['windows']['weekly']['reason']='RESET_PASSED';self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
        recent=S(server(bucket(row(r=EPOCH-2))),observed_at='2026-12-26T10:29:59Z',now='2026-12-26T10:29:59Z');self.assertEqual(compare_rollover(recent,new),'CYCLE_CONFIRMED')
    def test_ict_overflow_is_recheck(self):
        x=S(server(bucket(row(r=253402300799))),observed_at='9999-12-31T12:00:00Z',now='9999-12-31T12:00:00Z')['windows']['weekly'];self.assertEqual(x['state'],'RECHECK');self.assertEqual(x['reason'],'UNREPRESENTABLE_LOCAL_TIME');self.assertIsNone(x['exact_reset_ict'])
    def test_ui_exact_not_invented(self):self.assertEqual(U('unknown')['state'],'UNKNOWN')
    def test_ui_wrong_duration(self):self.assertEqual(U('Resets in 99d 0h')['state'],'UNKNOWN')
    def test_ui_bad_minute(self):self.assertEqual(U('Resets in 5h 61m')['state'],'UNKNOWN')
    def test_ui_passed_estimate(self):self.assertEqual(U('Resets in 0h 0m')['state'],'RECHECK')
    def test_rollover_confirmed_not_full(self):
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        new=S(server(bucket(row(u=5,r=EPOCH+10080*60))),observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        self.assertEqual(compare_rollover(old,new),'CYCLE_CONFIRMED');self.assertEqual(new['windows']['weekly']['remaining_percent'],95)
    def test_rollover_elapsed_not_enough(self):
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        new=S(server(bucket(row(u=100,r=EPOCH+60))),observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
    def test_rollover_ui_not_confirmed(self):
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        nxt=normalize_ui(account=A,limit_id=B,window_minutes=10080,remaining_percent=100,raw='Resets in 7d 0h',observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z',verified=True)
        self.assertEqual(compare_rollover(old,nxt),'UNVERIFIED')
    def test_rollover_missing_allowance(self):
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        new=S(server(bucket(row(u=0,r=EPOCH+10080*60)),ordinaryUsageAllowed=None),observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
    def test_ui_missing_source_verification(self):self.assertEqual(U(verified=False),{})
    def test_rollover_prior_invalid_percent(self):
        old=S(server(bucket(row(u=-5,r=EPOCH+60))))
        new=S(server(bucket(row(u=0,r=EPOCH+10080*60))),observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
    def test_rollover_wrong_account(self):
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        new=S(server(bucket(row(u=0,r=EPOCH+10080*60))),account='mock-other',observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        self.assertEqual(compare_rollover(old,new),'UNVERIFIED')
    def test_P04_two_ui_one_server_separate(self):
        def ui(ac,raw):return normalize_ui(account=ac,limit_id=B,window_minutes=10080,remaining_percent=90,raw=raw,observed_at=OBS,now=NOW,verified=True)
        rows=[ui('mock-2','Resets in 7d 0h'),ui('mock-3','Resets in 6d 12h'),S(account='mock-1')]
        self.assertEqual([r['account'] for r in rows],['mock-2','mock-3','mock-1']);self.assertEqual([r['windows']['weekly']['state'] for r in rows],['ESTIMATE','ESTIMATE','SERVER']);self.assertEqual([r['windows']['weekly']['exact_reset_utc'] for r in rows],[None,None,'2026-12-27T10:30:00+00:00']);self.assertEqual(compare_rollover(rows[0],rows[2]),'UNVERIFIED')
    def test_verified_literal_true_only(self):
        for v in [1,"yes","false",{},[True]]:
            self.assertEqual(S(verified=v)['state'],'UNKNOWN')
            self.assertEqual(U(verified=v),{})
    def test_rollover_rejects_malformed_untrusted_normalized_rows(self):
        import copy
        old=S(server(bucket(row(u=100,r=EPOCH+60))))
        new=S(server(bucket(row(u=5,r=EPOCH+10080*60))),observed_at='2026-12-26T10:32:00Z',now='2026-12-26T10:32:00Z')
        for patch in [{'source':'official_ui'},{'window_minutes':300},{'raw_reset_seconds':EPOCH+60},{'raw_reset_seconds':EPOCH+10**20},{'exact_reset_utc':'2026-12-28T10:30:00Z'}]:
            z=copy.deepcopy(new);z['windows']['weekly'].update(patch)
            self.assertEqual(compare_rollover(old,z),'UNVERIFIED')
        z=copy.deepcopy(old);z['windows']['weekly']['remaining_percent']=None
        self.assertEqual(compare_rollover(z,new),'UNVERIFIED')
        self.assertEqual(compare_rollover(None,new),'UNVERIFIED')
        self.assertEqual(compare_rollover(old,{'windows':[]}), 'UNVERIFIED')
if __name__=='__main__':unittest.main(verbosity=2)
