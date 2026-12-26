"""Local plan-only room receipt guard. No network, external writes or authority grant.

Caller supplies independently authenticated actor/role and authoritative task
contract. JSON-compatible state must be persisted with conditional revision by
the integrator before effects; this module cannot prove remote fencing.
"""
from copy import deepcopy

TYPES = {'TASK','ACK','START','CHECKPOINT','BLOCK','RESULT','QUESTION','DECISION'}
RANK = {'TASK':0,'ACK':1,'START':2,'CHECKPOINT':3,'BLOCK':3,'RESULT':4}

def _valid_str(x): return isinstance(x,str) and bool(x.strip()) and len(x)<=160 and '|' not in x
def _rev(x): return type(x) is int and x>=0
def empty(): return {'revision':0,'seen':{},'stage':{},'attempts':{},'dead':{}}

def decide(state, event, authority, own):
    """Return next state and decision; no actual action. A rejected message
    is not made authoritative, and self-/observer-/ACK events never execute."""
    s=deepcopy(state)
    required={'id','actor','to','type','task','revision','contract','source_id'}
    if not isinstance(event,dict) or not required<=event.keys() or not all(_valid_str(event[k]) for k in required-{'revision'}) or not _rev(event['revision']) or event['type'] not in TYPES:
        return s,'MALFORMED'
    if event['actor'] not in authority['actors'] or own not in authority['actors']:
        return s,'UNVERIFIED_ACTOR'
    if event['actor']==own:
        return s,'SELF_IGNORE'
    key=own+'|'+event['id']
    fingerprint=tuple(event[k] for k in ('actor','to','type','task','revision','contract'))
    if key in s['seen']:
        return s,'DUPLICATE_NOOP' if s['seen'][key]==list(fingerprint) else 'ID_CONFLICT_HOLD'
    task=authority['tasks'].get(event['task'])
    if event['task']!='none':
        if not task or event['revision']!=task['revision'] or event['contract']!=task['contract']:
            return s,'STALE_OR_UNMATCHED'
        if event['type']=='TASK' and (event['actor']!=authority['coordinator'] or event['to']!=task['assignee']):
            return s,'TASK_SCOPE_HOLD'
        if event['type'] in {'ACK','START','CHECKPOINT','BLOCK','RESULT'} and event['actor']!=task['assignee']:
            return s,'TASK_SCOPE_HOLD'
        if task.get('effective') is not True:
            return s,'AUTHORITY_HOLD'
    if event['to'] not in {own,'all'}:
        decision='OBSERVE_ONLY'
    elif event['type']=='TASK' and event['task']!='none' and task['assignee']==own:
        decision='PROPOSE_ACK_ONLY' # never execute from a room signal
    elif event['type']=='QUESTION' and event['to']==own:
        decision='PROPOSE_SCOPED_REPLY' # caller rechecks mandate
    elif event['type']=='QUESTION':
        decision='OBSERVE_ONLY'
    elif event['type']=='ACK': decision='ACK_NO_REPLY'
    else: decision='RECONCILE_ONLY'
    if decision!='OBSERVE_ONLY' and task is not None and event['type'] in RANK:
        sk=event['task']+'|'+str(event['revision'])+'|'+own
        prev=s['stage'].get(sk)
        if prev and RANK[event['type']]<RANK[prev]:
            return s,'OUT_OF_ORDER_NOOP'
        if prev=='RESULT' and event['type']!='RESULT':
            return s,'OUT_OF_ORDER_NOOP'
        s['stage'][sk]=event['type']
    s['seen'][key]=list(fingerprint)
    s['revision']+=1
    return s,decision

def record_failed(state,event_id,recipient,reason,max_attempts=2):
    """Record a bounded delivery failure without effects. Dead-letter only the ID."""
    if not all(_valid_str(x) for x in (event_id,recipient,reason)) or type(max_attempts) is not int or not 1<=max_attempts<=5:
        raise ValueError('invalid failure record')
    s=deepcopy(state); key=recipient+'|'+event_id
    if key in s['dead']: return s,'DEAD_ALREADY'
    count=s['attempts'].get(key,0)+1; s['attempts'][key]=count
    if count>=max_attempts:
        # Store only an approved stable code; never share arbitrary error text.
        code=reason if reason in {'timeout','rate_limit','transport','unavailable','auth_required','unknown'} else 'unknown'
        s['dead'][key]={'attempts':count,'reason':code}
        decision='DEAD_LETTER'
    else: decision='RETRY_ELIGIBLE'
    s['revision']+=1; return s,decision

def reconcile_pending(state, authoritative_outbox, own):
    """List unsent/unseen current IDs only. Actual adapter must reconcile
    ambiguous sends against the authoritative room before retransmission."""
    pending=[]; ids=set()
    for e in authoritative_outbox:
        if not isinstance(e,dict) or not _valid_str(e.get('id')) or e.get('to') not in {own,'all'}: continue
        key=own+'|'+e['id']
        if key not in state['seen'] and key not in state['dead'] and key not in ids:
            ids.add(key); pending.append(e['id'])
    return pending
