"""Allowlisted child-client event receipts; never forward private core objects."""
ALLOWED={'ignored','input_issue','status','method_changed','mathematical_penalty','draft_only','await_slots','await_presentation','await_demonstration','wait_for_child','wait_for_choice','offer_choices','say','clarify','capture_methods','preserved_slots','language_support','acknowledged','advance_ready'}
def public_event_result(result):
    if result is None:return {'advance_ready':True}
    if not isinstance(result,dict):return {'ignored':'unsupported_internal_result'}
    if any(k in result for k in('delivery','rubric','routes','worked_solution','expected','expected_by_slot')):return {'advance_ready':True}
    return {k:v for k,v in result.items()if k in ALLOWED and(isinstance(v,(str,bool,int,float))or(isinstance(v,list)and all(isinstance(x,str)for x in v)))}
