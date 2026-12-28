import unittest,json
from room_delivery_guard import *
A={'actors':['agent-1','agent-2','agent-3'],'coordinator':'agent-1','tasks':{'t':{'revision':2,'contract':'abc','assignee':'agent-2','effective':True}}}
def e(**kw):
    row={'id':'m1','actor':'agent-1','to':'agent-2','type':'TASK','task':'t','revision':2,'contract':'abc','source_id':'comment'}
    row.update(kw);return row
class Guard(unittest.TestCase):
    def d(self,state=None,own='agent-2',authority=A,**kw): return decide(empty() if state is None else state,e(**kw),authority,own)
    def test_target(self): self.assertEqual(self.d()[1],'PROPOSE_ACK_ONLY')
    def test_duplicate_delivery_ids_ignored(self):
        s,_=self.d(); self.assertEqual(self.d(s,source_id='redelivery'),(s,'DUPLICATE_NOOP'))
    def test_restart_json(self):
        s,_=self.d(); self.assertEqual(self.d(json.loads(json.dumps(s)))[1],'DUPLICATE_NOOP')
    def test_self(self): self.assertEqual(self.d(own='agent-1')[1],'SELF_IGNORE')
    def test_non_target(self): self.assertEqual(self.d(own='agent-3')[1],'OBSERVE_ONLY')
    def test_forged_sender(self): self.assertEqual(self.d(actor='unknown')[1],'UNVERIFIED_ACTOR')
    def test_wrong_scope(self): self.assertEqual(self.d(to='agent-3')[1],'TASK_SCOPE_HOLD')
    def test_wrong_actor(self): self.assertEqual(self.d(actor='agent-3')[1],'TASK_SCOPE_HOLD')
    def test_wrong_contract(self): self.assertEqual(self.d(contract='wrong')[1],'STALE_OR_UNMATCHED')
    def test_old_revision(self): self.assertEqual(self.d(revision=1)[1],'STALE_OR_UNMATCHED')
    def test_invalid_revision_bool(self): self.assertEqual(self.d(revision=True)[1],'MALFORMED')
    def test_revoked(self):
        a=deepcopy(A);a['tasks']['t']['effective']=False
        self.assertEqual(self.d(authority=a)[1],'AUTHORITY_HOLD')
    def test_id_collision(self):
        s,_=self.d();self.assertEqual(self.d(s,type='QUESTION')[1],'ID_CONFLICT_HOLD')
    def test_ack_no_loop(self):
        self.assertEqual(self.d(own='agent-1',actor='agent-2',to='agent-1',type='ACK')[1],'ACK_NO_REPLY')
    def test_result_then_start(self):
        s,_=self.d(own='agent-1',actor='agent-2',to='agent-1',type='RESULT')
        self.assertEqual(self.d(s,own='agent-1',actor='agent-2',to='agent-1',type='START',id='m2')[1],'OUT_OF_ORDER_NOOP')
    def test_backfill_once(self):
        s,_=self.d(); pending=reconcile_pending(s,[e(), e(id='m2'),e(id='m2'),e(id='m3',to='agent-3')],'agent-2')
        self.assertEqual(pending,['m2'])
    def test_dead_letter_isolated(self):
        s,x=record_failed(empty(),'m1','agent-2','timeout');self.assertEqual(x,'RETRY_ELIGIBLE')
        s,x=record_failed(s,'m1','agent-2','timeout');self.assertEqual(x,'DEAD_LETTER')
        self.assertEqual(reconcile_pending(s,[e(),e(id='m2')],'agent-2'),['m2'])
        self.assertEqual(record_failed(s,'m1','agent-2','timeout'),(s,'DEAD_ALREADY'))
    def test_question_not_execution(self):
        self.assertEqual(self.d(type='QUESTION',task='none',contract='none')[1],'PROPOSE_SCOPED_REPLY')
    def test_broadcast_question_observe_only(self):
        self.assertEqual(self.d(to="all",type="QUESTION",task="none",contract="none")[1],"OBSERVE_ONLY")
    def test_observer_does_not_mutate_own_stage(self):
        s,d=self.d(own='agent-3',actor='agent-2',to='agent-1',type='RESULT');self.assertEqual(d,'OBSERVE_ONLY');self.assertEqual(s['stage'],{})
        s,d=self.d(s,own='agent-3',actor='agent-2',to='agent-3',type='START',id='m2');self.assertEqual(d,'RECONCILE_ONLY');self.assertEqual(s['stage']['t|2|agent-3'],'START')
    def test_dead_letter_no_raw_reason(self):
        marker='SYNTHETIC_PRIVATE_NOTE';s,d=record_failed(empty(),'m1','agent-2',marker,max_attempts=1);self.assertEqual(d,'DEAD_LETTER');self.assertNotIn(marker,json.dumps(s));self.assertEqual(s['dead']['agent-2|m1']['reason'],'unknown')
        s,d=record_failed(empty(),'m1','agent-2','timeout',max_attempts=1);self.assertEqual(s['dead']['agent-2|m1']['reason'],'timeout')
    def test_invalid_delimiter(self): self.assertEqual(self.d(id="m|1")[1],"MALFORMED")
    def test_input_not_mutated(self):
        s=empty(); self.d(s); self.assertEqual(s,empty())
if __name__=='__main__': unittest.main(verbosity=2)
