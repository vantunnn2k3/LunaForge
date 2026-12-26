"""Offline normalizer; caller verifies own account/workspace/source; never reads credentials or dispatches."""
from datetime import datetime, timezone, timedelta
import math, re
ICT = timezone(timedelta(hours=7))
WINDOWS = {300:'five_hour',1440:'daily',10080:'weekly'}
# Proposed anomaly tolerances rather than provider guarantees. Max age configured by caller.
MAX_DELTA = {300:6*3600,1440:25*3600,10080:8*86400}

def parse_time(s):
    if not isinstance(s,str): return None
    try:
        t=datetime.fromisoformat(s.replace('Z','+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo is not None else None
    except (ValueError, OverflowError): return None

def ts(t): return t.isoformat() if t else None

def finite_pct(x): return type(x) in (int,float) and 0<=x<=100 and math.isfinite(x)

def header(account,bucket,observed,now,verified,freshness):
    obs, n = parse_time(observed),parse_time(now)
    if verified is not True or not isinstance(account,str) or not account or not isinstance(bucket,str) or not bucket:
        return None,'UNVERIFIED_ACCOUNT_SOURCE_OR_BUCKET'
    if not obs or not n or obs>n: return None,'INVALID_OBSERVED_AT'
    if type(freshness) is not int or not 1 <= freshness <= 604800: return None,'INVALID_FRESHNESS'
    if n-obs>timedelta(seconds=freshness): return None,'STALE_MEASUREMENT'
    return (obs,n),None

def fail(reason,account=None,bucket=None):
    return {'account':account,'limit_id':bucket,'state':'UNKNOWN','reason':reason,'windows':{},'dispatch':'NEVER'}

def normalize_server(result,*,account,limit_id,observed_at,now,verified=False,max_age_seconds=1800):
    times,error=header(account,limit_id,observed_at,now,verified,max_age_seconds)
    if error:return fail(error,account,limit_id)
    obs,n=times
    if not isinstance(result,dict):return fail('INVALID_PAYLOAD',account,limit_id)
    buckets=result.get('rateLimitsByLimitId')
    if buckets is not None:
        if not isinstance(buckets,dict):return fail('INVALID_BUCKET_MAP',account,limit_id)
        selected=buckets.get(limit_id);selected_from='rateLimitsByLimitId'
    else:
        selected=result.get('rateLimits');selected_from='rateLimits'
    if not isinstance(selected,dict) or selected.get('limitId')!=limit_id:return fail('MISSING_OR_MISMATCHED_BUCKET',account,limit_id)
    by_window={}; invalid=[]
    for slot in ('primary','secondary'):
        row=selected.get(slot)
        if row is None: continue
        if not isinstance(row,dict):invalid.append(slot);continue
        dur=row.get('windowDurationMins')
        if type(dur) is not int or dur not in WINDOWS:invalid.append(slot);continue
        by_window.setdefault(dur,[]).append((slot,row))
    if not by_window:return fail('NO_SUPPORTED_WINDOWS',account,limit_id)
    windows={}
    allowed=result.get('ordinaryUsageAllowed') if type(result.get('ordinaryUsageAllowed')) is bool else None
    for dur,rows in by_window.items():
        base={'window_minutes':dur,'observed_at':ts(obs),'source':'app_server','raw_reset_seconds':None,'exact_reset_utc':None,'exact_reset_ict':None,'estimated_reset_utc':None,'remaining_percent':None,'ordinary_usage_allowed':allowed,'confirmed_rollover':False}
        if len(rows)!=1:
            windows[WINDOWS[dur]]={**base,'state':'UNKNOWN','reason':'DUPLICATE_WINDOW','recheck':True};continue
        slot,row=rows[0]; raw=row.get('resetsAt'); used=row.get('usedPercent'); unit=row.get('unit','percent')
        base.update({'slot':slot,'raw_reset_seconds':raw if type(raw) is int else None,'raw_used_percent':used if finite_pct(used) else None})
        # Official app-server field usedPercent is integer; don't coerce strings/bool/floats.
        if type(used) is not int or not finite_pct(used) or unit not in ('percent','%'):
            windows[WINDOWS[dur]]={**base,'state':'UNKNOWN','reason':'INVALID_PERCENT_OR_UNIT','recheck':True};continue
        base['remaining_percent']=100-used
        if type(raw) is not int or raw<=0:
            windows[WINDOWS[dur]]={**base,'state':'UNKNOWN','reason':'INVALID_OR_MISSING_RESET_SECONDS','recheck':True};continue
        try: reset=datetime.fromtimestamp(raw,timezone.utc)
        except (ValueError,OverflowError,OSError):
            windows[WINDOWS[dur]]={**base,'state':'RECHECK','reason':'IMPLAUSIBLE_EPOCH','recheck':True};continue
        if reset<=n:
            reason='RESET_PASSED' if abs((reset-obs).total_seconds())<=MAX_DELTA[dur] else 'IMPLAUSIBLE_PAST_EPOCH'
            windows[WINDOWS[dur]]={**base,'state':'RECHECK','reason':reason,'recheck':True};continue
        if (reset-obs).total_seconds()>MAX_DELTA[dur]:
            windows[WINDOWS[dur]]={**base,'state':'RECHECK','reason':'IMPLAUSIBLE_EPOCH_OR_MILLISECONDS','recheck':True};continue
        try: local_reset=reset.astimezone(ICT)
        except (ValueError,OverflowError,OSError):
            windows[WINDOWS[dur]]={**base,'state':'RECHECK','reason':'UNREPRESENTABLE_LOCAL_TIME','recheck':True};continue
        windows[WINDOWS[dur]]={**base,'state':'SERVER','reason':None,'exact_reset_utc':ts(reset),'exact_reset_ict':ts(local_reset),'recheck':False}
    return {'state':'NORMALIZED' if not invalid else 'PARTIAL','account':account,'limit_id':limit_id,'observed_at':ts(obs),'selected_from':selected_from,'invalid_slots':invalid,'windows':windows,'dispatch':'NEVER'}

UI_RE=re.compile(r'^Resets in (?:(\d+)d(?: |$))?(?:(\d+)h(?: |$))?(?:(\d+)m)?$')
def normalize_ui(*,account,limit_id,window_minutes,remaining_percent,raw,observed_at,now,verified=False,max_age_seconds=1800):
    times,error=header(account,limit_id,observed_at,now,verified,max_age_seconds)
    if error:return fail(error,account,limit_id)
    obs,n=times
    if type(window_minutes) is not int or window_minutes not in WINDOWS or not finite_pct(remaining_percent):return fail('INVALID_WINDOW_OR_PERCENT',account,limit_id)
    w={'source':'official_ui','window_minutes':window_minutes,'remaining_percent':remaining_percent,'observed_at':ts(obs),'raw_display':None,'raw_reset_seconds':None,'exact_reset_utc':None,'exact_reset_ict':None,'estimated_reset_utc':None,'estimated_reset_ict':None,'confirmed_rollover':False,'rounding_error_bound':None,'recheck':True}
    m=UI_RE.fullmatch(raw) if isinstance(raw,str) and len(raw)<=64 else None
    if not m or raw != raw.strip() or not any(x is not None for x in m.groups()):w.update(state='UNKNOWN',reason='RAW_DISPLAY_UNPARSEABLE')
    else:
        try:
            d,h,mins=(int(x or 0) for x in m.groups());delta=d*86400+h*3600+mins*60
            if delta>MAX_DELTA[window_minutes] or (m.group(1) is not None and h>=24) or mins>=60:raise ValueError()
            estimate=obs+timedelta(seconds=delta)
            w.update(raw_display=raw,state='ESTIMATE' if estimate>n else 'RECHECK',reason='ROUNDED_UI_NO_GUARANTEED_BOUND' if estimate>n else 'ESTIMATE_PASSED_READ_AGAIN',estimated_reset_utc=ts(estimate),estimated_reset_ict=ts(estimate.astimezone(ICT)),resolution='minute' if m.group(3) is not None else ('hour' if m.group(2) is not None else 'day'))
        except (ValueError,OverflowError):w.update(state='UNKNOWN',reason='IMPLAUSIBLE_RAW_DISPLAY')
    return {'state':'NORMALIZED','account':account,'limit_id':limit_id,'observed_at':ts(obs),'windows':{WINDOWS[window_minutes]:w},'dispatch':'NEVER'}

def compare_rollover(previous,current,window='weekly'):
    """Never grant budget from elapsed time or countdown only; requires new server evidence."""
    if not isinstance(previous,dict) or not isinstance(current,dict):return 'UNVERIFIED'
    if not all(isinstance(previous.get(k),str) and previous[k] and previous[k]==current.get(k) for k in ('account','limit_id')):return 'UNVERIFIED'
    if window not in WINDOWS.values():return 'UNVERIFIED'
    dur=next(d for d,name in WINDOWS.items() if name==window)
    aw=previous.get('windows'); bw=current.get('windows')
    if not isinstance(aw,dict) or not isinstance(bw,dict):return 'UNVERIFIED'
    a=aw.get(window); b=bw.get(window)
    if not isinstance(a,dict) or not isinstance(b,dict):return 'UNVERIFIED'
    old=a.get('raw_reset_seconds'); new=b.get('raw_reset_seconds'); oldobs=parse_time(a.get('observed_at')); newobs=parse_time(b.get('observed_at'))
    if (a.get('source')!='app_server' or b.get('source')!='app_server'
        or a.get('window_minutes')!=dur or b.get('window_minutes')!=dur
        or not (a.get('state')=='SERVER' or (a.get('state')=='RECHECK' and a.get('reason')=='RESET_PASSED'))
        or b.get('state')!='SERVER' or type(old) is not int or type(new) is not int or old<=0 or new<=0
        or not oldobs or not newobs or newobs<=oldobs
        or parse_time(previous.get('observed_at'))!=oldobs or parse_time(current.get('observed_at'))!=newobs
        or not finite_pct(a.get('remaining_percent'))):return 'UNVERIFIED'
    try:
        ot=datetime.fromtimestamp(old,timezone.utc); nt=datetime.fromtimestamp(new,timezone.utc)
    except (ValueError,OverflowError,OSError):return 'UNVERIFIED'
    if (abs((ot-oldobs).total_seconds())>MAX_DELTA[dur] or newobs<ot or nt<=newobs or nt<=ot or (nt-newobs).total_seconds()>MAX_DELTA[dur]
        or parse_time(b.get('exact_reset_utc'))!=nt
        or (a.get('state')=='SERVER' and (ot<=oldobs or (ot-oldobs).total_seconds()>MAX_DELTA[dur] or parse_time(a.get('exact_reset_utc'))!=ot))
        or b.get('ordinary_usage_allowed') is not True or not finite_pct(b.get('remaining_percent')) or b['remaining_percent']<=0):return 'UNVERIFIED'
    return 'CYCLE_CONFIRMED'
