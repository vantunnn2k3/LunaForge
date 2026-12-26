"""Cross-module synthetic integration: shared exact alias, role authority and output claims.
No external message or remote write. Verify each store separately and reconcile before each action.
"""
import hashlib,tempfile,unittest
from pathlib import Path
from peer_job_envelope import PeerBoard,PeerError
from peer_outbox import LocalOutbox,OutboxError
import tasks
NOW="2026-12-26T12:22:00Z"
ACTORS=["agent-1","agent-2","agent-3"]
def h(s):return hashlib.sha256(s.encode()).hexdigest()
def req(job,actor):return dict(job_id=job,project_id="demo",request_id="request-"+job,origin_agent=actor,reply_to_ref="alias-route-"+job,request_fingerprint=h("fixture:"+job))
def cred(actor,tag):return (actor,"session-"+tag,"ticket-"+tag)
def args(board,job):
 s=board.snapshot();j=s["jobs"][job]
 return job,j["version"],j["epoch"],j["revision"],s["rev"]
class Joined(unittest.TestCase):
 def setUp(self):
  self.b=PeerBoard(ACTORS)
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.o=LocalOutbox(Path(self.tmp.name)/"outbox.sqlite")
 def rev(self):return self.o.snapshot()["revision"]
 def register(self,job,actor):
  c=cred(actor,job+"-lead");self.b.register(req(job,actor),c,self.b.snapshot()["rev"],now=NOW)
  j=self.b.snapshot()["jobs"][job]
  self.o.register(job,j["version"],j["origin_agent"],j["reply_to_ref"],envelope_verified=True,expected_rev=self.rev())
  return c
 def complete(self,job,c,other):
  actor=c[0];w=cred(other,job+"-worker")
  self.b.plan(*args(self.b,job),c,[dict(id="part",actor=other,intent="same fixture intent",goal="same fixture goal",writes=["synthetic/"+job],needs=[])])
  self.b.claim_part(*args(self.b,job),"part",w,now=NOW)
  self.assertEqual(self.b.authorize_part(job,1,1,self.b.snapshot()["rev"],"part",w,["synthetic/"+job+"/x"]),["synthetic/"+job+"/x"])
  self.b.accept_part(*args(self.b,job),"part",w,["synthetic/"+job+"/x"],evidence="fixture result",now=NOW)
  with self.assertRaises((PeerError,tasks.TaskError)):self.b.review_part(*args(self.b,job),"part",w,other,evidence="self review not accepted",now=NOW)
  self.b.review_part(*args(self.b,job),"part",w,actor,evidence="independent fixture check",now=NOW)
  self.b.complete_work(*args(self.b,job),c)
  j=self.b.snapshot()["jobs"][job];self.assertEqual(j["state"],"work_complete")
  self.o.record_knowledge(job,j["version"],h("result:"+job),scope_terminal=True,final_accepted=True,evidence_verified=True,expected_rev=self.rev())
  return j
 def claim(self,j,actor,verified=False):
  return self.o.claim(j["job_id"],j["version"],actor,j["reply_to_ref"],"attempt-"+j["job_id"],actor_verified=True,route_verified=verified,expected_rev=self.rev())
 def test_three_independent_origins_joined(self):
  jobs=[]
  for i,actor in enumerate(ACTORS):
   job="j"+str(i+1);c=self.register(job,actor);jobs.append(self.complete(job,c,ACTORS[(i+1)%3]))
  for j in jobs:
   actual=self.o.snapshot()["state"]["jobs"][j["job_id"]];self.assertEqual(actual["origin"],j["origin_agent"]);self.assertEqual(actual["route_alias"],j["reply_to_ref"])
   with self.assertRaises(OutboxError):self.claim(j,next(x for x in ACTORS if x!=j["origin_agent"]),True)
   self.assertEqual(self.claim(j,j["origin_agent"])["decision"],"PENDING_ORIGIN_INBOX")
   self.assertEqual(self.o.snapshot()["state"]["jobs"][j["job_id"]]["versions"]["1"]["attempts"],[])
 def test_transfer_does_not_change_delivery_origin(self):
  c=self.register("j-handoff","agent-2");j=self.b.snapshot()["jobs"]["j-handoff"];new=cred("agent-3","handoff-new")
  proof={"job_id":j["job_id"],"version":1,"epoch":1,"job_revision":j["revision"],"old_actor":c[0],"old_session":c[1],"old_ticket":c[2],"kind":"stopped","verified":True,"verified_by":"agent-1","old_running":False,"old_can_write":False,"fence_verified":False,"evidence_ref":"alias-stop"}
  self.b.transfer(*args(self.b,"j-handoff"),c,new,proof,checkpoint="alias-checkpoint",now=NOW)
  j=self.b.snapshot()["jobs"]["j-handoff"];self.assertEqual(j["origin_agent"],"agent-2");self.assertEqual(j["coordinator"],"agent-3");self.assertEqual(j["epoch"],2)
  self.assertEqual(self.o.snapshot()["state"]["jobs"]["j-handoff"]["route_alias"],j["reply_to_ref"])
 def test_scope_denial_does_not_stop_disjoint(self):
  a=self.register("ja","agent-1");b=self.register("jb","agent-2")
  self.b.plan(*args(self.b,"ja"),a,[dict(id="part",actor="agent-3",intent="check",goal="same",writes=["synthetic/ja"],needs=[])])
  c=cred("agent-3","ja-part");self.b.claim_part(*args(self.b,"ja"),"part",c,now=NOW)
  before=self.b.snapshot()
  with self.assertRaises((PeerError,tasks.TaskError)):self.b.authorize_part("ja",1,1,before["rev"],"part",c,["synthetic/jb/private"])
  self.assertEqual(before,self.b.snapshot())
  self.assertEqual(self.complete("jb",b,"agent-3")["state"],"work_complete")
 def test_version_and_uncertain_delivery(self):
  c=self.register("jv","agent-1");j=self.complete("jv",c,"agent-2")
  self.assertEqual(self.claim(j,"agent-1",True)["decision"],"CLAIMED_PLAN_ONLY")
  self.o.timeout("jv",1,"agent-1",j["reply_to_ref"],"attempt-jv",actor_verified=True,expected_rev=self.rev())
  # The complete work cannot roll back; a new verified logical version comes from the trusted control plane.
  self.o.register("jv",2,"agent-1",j["reply_to_ref"],envelope_verified=True,expected_rev=self.rev())
  self.o.record_knowledge("jv",2,h("result:v2"),scope_terminal=True,final_accepted=True,evidence_verified=True,expected_rev=self.rev())
  self.assertEqual(self.o.claim("jv",2,"agent-1",j["reply_to_ref"],"attempt-v2",actor_verified=True,route_verified=True,expected_rev=self.rev())["decision"],"RECONCILE_PREDECESSOR")
 def test_alias_not_url_or_two_formats(self):
  for bad in ["private-route-other","https://example.invalid/private","alias-UpperCase"]:
   with self.assertRaises(OutboxError):self.o.register("z",1,"agent-1",bad,envelope_verified=True,expected_rev=self.rev())

 def test_board_change_propagates_outbox_version_no_automatic_send(self):
  c=self.register("j-change","agent-2")
  self.b.plan(*args(self.b,"j-change"),c,[dict(id="part",actor="agent-3",intent="revise",goal="active",writes=["synthetic/j-change"],needs=[])])
  w=cred("agent-3","j-change-worker");self.b.claim_part(*args(self.b,"j-change"),"part",w,now=NOW)
  old=self.b.snapshot()["jobs"]["j-change"]
  self.b.invalidate(*args(self.b,"j-change"),c,dict(request_id=old["request_id"],version=1,kind="change",verified=True,evidence_ref="alias-owner-change",new_fingerprint=h("changed")))
  current=self.b.snapshot()["jobs"]["j-change"]
  self.assertEqual(current["version"],2);self.assertEqual(current["reply_to_ref"],old["reply_to_ref"]);self.assertEqual(current["state"],"needs_replan")
  self.o.register("j-change",2,current["origin_agent"],current["reply_to_ref"],envelope_verified=True,expected_rev=self.rev())
  with self.assertRaises((PeerError,tasks.TaskError)):self.b.authorize_part("j-change",1,1,self.b.snapshot()["rev"],"part",w,["synthetic/j-change"])
  record=self.o.snapshot()["state"]["jobs"]["j-change"]["versions"];self.assertEqual(record["1"]["delivery"],"SUPERSEDED");self.assertEqual(record["2"]["knowledge"],"WORKING")
  with self.assertRaises(OutboxError):self.o.claim("j-change",2,current["origin_agent"],current["reply_to_ref"],"attempt-new",actor_verified=True,route_verified=True,expected_rev=self.rev())
