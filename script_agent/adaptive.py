"""Compile approved Grade 1 contracts; prepare all speech before playback.

No imports from curriculum authoring artifacts. Runtime grading never calls a model.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
from .adaptive_session import fingerprint, classify, STRUCTURED_METHODS
from .content_quality import MATH_PROFILES

SCHEMA='grade1-adaptive-script-1.2'
MATH_SCHEMA='math-adaptive-script-1.0'
ADAPTIVE_SCHEMAS={SCHEMA,MATH_SCHEMA}
MATH_TEACHING_FORMAT='math-adaptive-teaching-1.0'
MATH_ASSESSMENT_FORMAT='math-adaptive-assessment-1.0'
TERMINALS={'END_SKILL_INDEPENDENT','END_SKILL_AFTER_REVISION','END_SKILL_NEEDS_REVISION','END_SKILL_SUPPORT_NEEDED','WAIT_OR_OFFER_CHILD_CHOICES','WAIT_FOR_MISSING_SLOT'}

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def implementation_key():
    root=Path(__file__).parent
    return hashlib.sha256(b''.join((root/name).read_bytes()for name in('adaptive.py','adaptive_session.py','adaptive_runtime.py','adaptive_teaching.py','content_quality.py','public_events.py'))).hexdigest()

def is_adaptive(c,a):
    return str(a.get('schema_version','')).startswith(('grade1-adaptive','math-adaptive')) or 'adaptive_policy'in a or c.get('script_agent_brief',{}).get('format_version') in ('grade1-teaching-plan-1.0',MATH_TEACHING_FORMAT) or(c.get('grade')==1 and 'teaching_sequence'in c)

def _validate_pair(c,a):
    def need(ok,msg):
        if not ok:raise ValueError('Adaptive contract: '+msg)
    grade=c.get('grade')
    need(type(grade)is int and grade==a.get('grade') and grade in (1,*MATH_PROFILES),'Matching supported grade required')
    need(c.get('subject')==a.get('subject'),'subject mismatch')
    format_version=c.get('script_agent_brief',{}).get('format_version')
    if grade==1:
        need((c.get('card_version'),format_version)in((2,'grade1-teaching-plan-1.0'),(3,'grade1-teaching-plan-1.1'),(4,'grade1-teaching-plan-1.1')),'unsupported concept format')
        need((c['card_version'],a.get('card_version'),a.get('schema_version'))in((2,4,'grade1-adaptive-assessment-1.1'),(3,5,'grade1-adaptive-assessment-1.2'),(3,6,'grade1-adaptive-assessment-1.3'),(3,7,'grade1-adaptive-assessment-1.3'),(4,7,'grade1-adaptive-assessment-1.3'),(4,8,'grade1-adaptive-assessment-1.3')),'unsupported assessment format')
    else:
        need(c.get('subject')=='math' and format_version==MATH_TEACHING_FORMAT,f'unsupported Grade {grade} teaching format')
        need(a.get('schema_version')==MATH_ASSESSMENT_FORMAT,f'unsupported Grade {grade} assessment format')
    need(a.get('linked_concept')=={'concept_id':c['concept_id'],'concept_version':c['card_version']},'concept linkage mismatch')
    def index(items,label):
        need(isinstance(items,list) and bool(items),'missing '+label)
        result={i['id']:i for i in items};need(len(result)==len(items),'duplicate '+label);return result
    steps=index(c['teaching_sequence'],'steps');skills=index(a['skills'],'skills');qs=index(a['questions'],'questions');mis=index(a['misconceptions'],'misconceptions')
    outcomes=index(c['learning_outcomes'],'outcomes');assets={x['asset_id']for x in c['assets_required']};sources={x['id']for f in('explanations','examples')for x in c[f]}
    need({s['concept_outcome_ref']for s in skills.values()}==set(outcomes),'outcome coverage mismatch')
    for st in steps.values():
        need(st['learning_outcome_ref']in outcomes,'step outcome unresolved')
        need(set(st['teaching_refs'])<=sources,'step source unresolved')
        need(all(v['asset_id']in assets for v in st['visual_states']),'step asset unresolved')
        if c['card_version']>=3 or grade in MATH_PROFILES:
            beats=st.get('presentation_beats',[])
            need(bool(beats)and len({b['id']for b in beats})==len(beats),'missing/duplicate teaching beats')
            need([line for b in beats for line in b['speech']]==st['suggested_child_facing_lines'],'beat speech mismatch')
            need(all(v['asset_id']in assets for b in beats for v in b['visual_states']),'beat asset unresolved')
        need(bool(st['suggested_child_facing_lines']) and all(isinstance(t,str)and t.strip()for t in st['suggested_child_facing_lines']),'missing authored speech')
    visited=set();visiting=set()
    def visit(sid):
        need(sid in skills,'prerequisite unresolved');need(sid not in visiting,'prerequisite cycle')
        if sid in visited:return
        visiting.add(sid)
        for dep in skills[sid]['prerequisite_skill_ids']:visit(dep)
        visiting.remove(sid);visited.add(sid)
    bound=set();order=list(steps)
    for b in a['checkpoint_bindings']:
        need(b['after_concept_step_id']in steps,'checkpoint step unresolved')
        for sid in b['eligible_skill_ids']:
            need(sid in skills,'checkpoint skill unresolved');bound.add(sid)
            need(order.index(skills[sid]['concept_step_ref'])<=order.index(b['after_concept_step_id']),'assessment before teaching')
    for sid,s in skills.items():
        visit(sid);need(s['concept_step_ref']in steps,'skill step unresolved')
        need(not s['required']or(sid in bound and not steps[s['concept_step_ref']]['optional_extension']),'required skill unreachable')
        need(set(s['misconception_ids'])<=set(mis),'skill misconception unresolved')
        need(set(s['reteaching']['teaching_refs'])<=sources and set(s['reteaching']['concept_step_refs'])<=set(steps),'reteaching source unresolved')
        need(all(v['asset_id']in assets for v in s['reteaching']['visual_refs']),'support asset unresolved')
        need(s['entry_node']==s['nodes']['entry'],'entry node mismatch')
        for purpose,qid in s['nodes'].items():need(qid in qs and qs[qid]['skill_id']==sid and qs[qid]['purpose']==purpose,'skill node mismatch')
        support_item=qs[s['nodes']['support']]
        for visual in s['reteaching']['visual_refs']:
            if visual['asset_id'].endswith('_support'):
                need(visual.get('model')==support_item['stimulus'],'support stimulus mismatch')
                need(s['reteaching']['child_facing_lines']==support_item['worked_solution']['speech'],'support speech mismatch')
        fresh=[fingerprint(qs[qid])for purpose,qid in s['nodes'].items()if purpose!='support'];need(len(set(fresh))==len(fresh),'non-fresh assessment variants')
    reserve_models=set()
    primary_models={fingerprint(q) for q in qs.values() if not q.get('revision_reserve')}
    taught_models={fingerprint({'stimulus':v['model']}) for s in steps.values() for b in s.get('presentation_beats',[])
                  for v in b['visual_states'] if 'model' in v}
    for q in qs.values():
        need(q['skill_id']in skills,'question skill unresolved')
        if q['purpose'] not in ('support','diagnostic'):
            need(fingerprint(q) not in taught_models,'independent item repeats a teaching model')
        worked=q.get('worked_solution')
        if worked and (grade in MATH_PROFILES or a.get('card_version',0)>=7):
            need(len(worked['speech'])==len(worked['actions']),'worked demonstration needs one action per spoken beat')
        if q.get('revision_reserve'):
            model=fingerprint(q)
            need(q['purpose']in ('verify','diagnostic','transfer','verify_after_support') and model not in primary_models|reserve_models,'invalid or repeated reserve')
            reserve_models.add(model)
        need(set(q['routes'])=={'correct','incorrect','partial','incomplete','help_requested','answer_requested','unclear'},'missing question routes')
        for target in q['routes'].values():
            need(target in TERMINALS or(target in qs and qs[target]['skill_id']==q['skill_id']),'unknown/cross-skill route')
            if target in qs:need(not qs[target].get('revision_reserve'),'revision reserves are selected only by the freshness rule')
        slots=index(q['delivery']['response_slots'],'slots')
        need(classify(q,{s['id']:s['expected']for s in slots.values()})['outcome']=='correct','invalid expected criteria')
        for s in slots.values():
            need(s['response_type']in('number','number_sequence','unordered_number_pair','choice','action_state',*STRUCTURED_METHODS)and bool(s['interaction']['capture_methods']),'unsupported slot')
            if 'number_word_format' in s:
                need(grade==3 and s['response_type']=='number' and s['number_word_format']=='grade3_metric_integers','invalid number word format')
            if s['response_type'] in STRUCTURED_METHODS:
                need(set(s['interaction']['capture_methods'])<=STRUCTURED_METHODS[s['response_type']],'invalid construction capture method')
            if s['response_type']=='counter_arrangement':
                ids=s['interaction']['counter_ids']
                need(isinstance(ids,list) and 1<=len(ids)<=32 and len(ids)==len(set(ids)) and all(isinstance(x,str) for x in ids),'invalid counter pool')
                if 'initial_groups' in s['interaction']:
                    groups=s['interaction']['initial_groups']
                    flat=[item for group in groups for item in group]
                    need(len(flat)==len(ids) and set(flat)==set(ids),'invalid initial counter arrangement')
            if s['response_type']=='chip_drawing':
                bins=s['interaction']['chips_available_by_column']
                need(isinstance(bins,list) and len(bins)==3 and all(type(n)is int and 1<=n<=9 for n in bins),'invalid chip tray')
            if s['response_type']=='array_layout':
                ids=s['interaction']['tile_ids']
                need(isinstance(ids,list) and 1<=len(ids)<=32 and all(isinstance(x,str) for x in ids) and len(ids)==len(set(ids)),'invalid array tile pool')
                need(s['interaction'].get('separator_axis') in (None,'rows','columns'),'invalid array separator axis')
                expected=s['expected']
                need(sum(map(sum,expected['grid']))+expected['leftover']==len(ids),'array result must preserve the tile count')
                if 'fixed_grid' in s['interaction']:
                    need(s['interaction']['fixed_grid']==[len(expected['grid']),len(expected['grid'][0])],'fixed grid must match the expected layout')
            if s['response_type'] in ('grid_trace','grid_pattern'):
                dims=s['interaction']['board_size' if s['response_type']=='grid_trace' else 'grid_size']
                need(isinstance(dims,list) and len(dims)==2 and all(type(n)is int and 1<=n<=16 for n in dims),'invalid grid dimensions')
                if s['response_type']=='grid_pattern':
                    symbols=s['interaction']['cell_symbols']
                    need(isinstance(symbols,list) and len(symbols)>=2 and all(isinstance(x,str) and x for x in symbols)
                         and len(set(symbols))==len(symbols),'invalid pattern symbols')
            if s['response_type'] in ('category_sort','tally_table'):
                labels=s['interaction']['categories']
                need(isinstance(labels,list) and 2<=len(labels)<=32 and all(isinstance(x,str) and x for x in labels)
                     and len(set(labels))==len(labels),'invalid category labels')
                if s['response_type']=='category_sort':
                    ids=s['interaction']['item_ids']
                    need(isinstance(ids,list) and 1<=len(ids)<=32 and all(isinstance(x,str) and x for x in ids)
                         and len(set(ids))==len(ids),'invalid sort item pool')
                else:
                    need(s['interaction']['orientation'] in ('across','down'),'invalid tally table orientation')
            if s['response_type'] in ('graph_header','graph_marks'):
                groups=s['interaction']['categories']
                max_groups=32 if s['response_type']=='graph_marks' and s['interaction'].get('line_plot') else 4
                need(isinstance(groups,list) and 2<=len(groups)<=max_groups and all(isinstance(x,str) and x for x in groups)
                     and len(set(groups))==len(groups),'invalid graph categories')
                if s['response_type']=='graph_header':
                    titles=s['interaction']['titles']
                    need(isinstance(titles,list) and 2<=len(titles)<=4 and all(isinstance(x,str) and x for x in titles)
                         and len(set(titles))==len(titles),'invalid graph titles')
                else:
                    height=s['interaction']['axis_cells']
                    need(type(height)is int and 1<=height<=50,'invalid graph cell limit')
            if s['response_type']=='coin_counts':
                denoms=s['interaction']['denominations']
                limit=s['interaction']['max_per_kind']
                need(isinstance(denoms,list) and denoms==[25,10,5,1] and type(limit)is int and 1<=limit<=100,'invalid coin tray')
            if s['response_type']=='unit_spans':
                board=s['interaction']['board_end']
                count=s['interaction']['max_spans']
                width=s['interaction']['unit_width']
                need(type(board)is int and 1<=board<=256 and type(count)is int and 1<=count<=32
                     and type(width)is int and 1<=width<=board,'invalid unit placement board')
                need(all(end-start==width for start,end in s['expected']),'unit placements must keep the declared width')
            if s['response_type']=='polygon_path':
                limit=s['interaction']['board_limit']
                edges=s['interaction']['required_edges']
                need(type(limit)is int and 1<=limit<=16 and isinstance(edges,list) and len(edges)<=6,'invalid polygon board')
                need(all(isinstance(edge,list) and len(edge)==2 and edge[0]!=edge[1] and
                         all(isinstance(point,list) and len(point)==2 and all(type(n)is int and 0<=n<=limit for n in point)
                             for point in edge) for edge in edges),'invalid required polygon edges')
            if s['response_type'] in ('piece_cover','share_partition'):
                size=s['interaction']['atom_count']
                need(type(size)is int and 2<=size<=48,'invalid shape board')
                if s['response_type']=='piece_cover':
                    regions=s['interaction']['regions']
                    limit=s['interaction']['piece_limit']
                    need(isinstance(regions,dict) and 1<=len(regions)<=48 and type(limit)is int and 1<=limit<=12,'invalid piece tray')
                    need(all(isinstance(key,str) and key and isinstance(cells,list) and cells and
                             all(type(i)is int and 0<=i<size for i in cells) and len(set(cells))==len(cells)
                             for key,cells in regions.items()),'invalid shape placement region')
                else:
                    adjacent=s['interaction']['adjacent_atoms']
                    need(isinstance(adjacent,list) and len(adjacent)==size and
                         all(isinstance(neighbors,list) and all(type(i)is int and 0<=i<size and i!=j for i in neighbors)
                             for j,neighbors in enumerate(adjacent)),'invalid share adjacency')
                    need(all(j in adjacent[i] for j,neighbors in enumerate(adjacent) for i in neighbors),'asymmetric share adjacency')
            if 'currency_unit' in s:
                need(s['response_type']=='number' and s['currency_unit'] in ('cents','dollars'),'invalid currency unit')
            if 'option_set'in s:
                opts=s['option_set']['options'];ids=[o['id']for o in opts];values=[json.dumps(o['canonical_response'],sort_keys=True)for o in opts]
                need(len(set(ids))==len(ids)and len(set(values))==len(values),'duplicate options')
                need(set(s['option_set']['display_order'])==set(ids),'option order invalid')
                need(s['expected']in[o['canonical_response']for o in opts],'correct option missing')
        for sig in q['rubric']['misconception_signatures']:
            need(sig['misconception_id']in mis and set(sig['slot_values'])<=set(slots)and set(sig.get('require_correct_slots',[]))<=set(slots),'signature unresolved')
    if c['card_version']>=3 or grade in MATH_PROFILES:
        from .content_quality import review_pair
        quality=review_pair(c,a);need(not quality['errors'],'content quality contract: '+str(quality['errors']))
    need(a['preparation_policy']['mode']=='prepare_content_before_playback_select_branches_at_runtime','preparation mode mismatch')
    return True

def validate_pair(c,a):
    try:return _validate_pair(c,a)
    except (KeyError,TypeError,IndexError,AttributeError)as exc:
        raise ValueError('Adaptive contract: missing or malformed field '+str(exc))from None

def reveal(q):
    """Child speech for active item only; action geometry never enters speech."""
    if 'worked_solution'in q:
        worked=q['worked_solution']
        if len(worked['speech'])==len(worked['actions']):
            return {'speech':copy.deepcopy(worked['speech']),'actions':copy.deepcopy(worked['actions']),
                    'worked_beats':True}
        return {'speech':copy.deepcopy(worked['speech']),'actions':[{'op':'show_active_worked_solution','expected_by_slot':copy.deepcopy(worked['expected_by_slot']),'demonstration':worked['actions']}]}
    lines=[];actions=[]
    for s in q['delivery']['response_slots']:
        v=s['expected'];kind=s['response_type']
        if kind=='action_state':
            lines.append('Line up the ends. Keep both objects the same length.');actions.append({'slot_id':s['id'],'state':v})
        elif kind=='choice':
            opts=s.get('option_set',{}).get('options',[]);label=next((o['audio_label']for o in opts if o['canonical_response']==v),str(v))
            lines.append(s['prompt']+' '+label+'.')
        elif isinstance(v,list):lines.append(s['prompt']+' '+', '.join(map(str,v))+'.')
        else:lines.append(s['prompt']+' '+str(v)+'.')
    return {'speech':lines,'actions':actions}

def compile_lesson(c,a,**ignored):
    validate_pair(c,a);c=copy.deepcopy(c);a=copy.deepcopy(a)
    events=[{'id':'opening','type':'opening','speech':[c['script_agent_brief']['opening_invitation']]}]
    from .adaptive_teaching import vocabulary_lines
    seen_terms=set()
    for step in c['teaching_sequence']:
        definitions=[]if 'presentation_beats'in step else vocabulary_lines(c,step,seen_terms)
        events.append({'id':step['id'],'type':'teaching','optional':step['optional_extension'],'speech':definitions+step['suggested_child_facing_lines'],'visual_states':step['visual_states'],'actions':step['demonstration_actions'],'source_refs':step['teaching_refs']})
    for event,step in zip(events[1:],c['teaching_sequence']):
        if 'presentation_beats'in step:event['beats']=copy.deepcopy(step['presentation_beats'])
    events.append({'id':'recap','type':'recap','speech':[c['objective']['recap_text']]})
    branches={q['id']:{'slots':copy.deepcopy(q['delivery']['response_slots']),'stimulus':q['stimulus'],'feedback':q['feedback'],'reveal':reveal(q)}for q in a['questions']}
    support={s['id']:{'speech':s['reteaching']['child_facing_lines'],'visual_states':s['reteaching']['visual_refs'],'actions':[s['reteaching']['demonstration']]}for s in a['skills']}
    for skill in a['skills']:
        q=next(q for q in a['questions']if q['id']==skill['nodes']['support'])
        if 'worked_solution'in q:
            support[skill['id']].update(reveal(q),stimulus=copy.deepcopy(q['stimulus']),visual_states=[])
    schema=SCHEMA if c['grade']==1 else MATH_SCHEMA
    return {'schema_version':schema,'implementation_key':implementation_key(),'concept_id':c['concept_id'],'grade':c['grade'],'subject':c['subject'],'content_key':digest({'concept':c,'assessment':a,'compiler':schema}),
      'events':events,'checkpoint_bindings':copy.deepcopy(a['checkpoint_bindings']),'branches':branches,'support':support,'source_cards':{'concept':c,'assessment':a},'readiness':{'concept_review_status':c.get('review_status'),'assessment_readiness':a.get('readiness'),'teaching_review':c.get('teaching_review'),'ready_for_delivery':False},
      'delivery_policy':{'mode':'runtime_selected_branches','model_calls_during_assessment':0,'requires_player_receipts':True}}

def distribute_beats(event,protected):
    owner={line:i for i,b in enumerate(event['beats'])for line in b['speech']}
    assigned=[[]for _ in event['beats']]
    lines=event['speech']
    for j,line in enumerate(lines):
        i=owner.get(line)
        if i is None:i=next((owner[x]for x in lines[j+1:]if x in owner),len(assigned)-1)
        assigned[i].append(line)
    for beat,speech in zip(event['beats'],assigned):beat['speech']=speech


def prepare_lesson(plan,model=None,on_segment=None,cache=None,**ignored):
    result=copy.deepcopy(plan);logs=[]
    from .adaptive_teaching import write_step,check_speech
    recent_connections=[]
    for ev in result['events']:
        cache_entry=None
        if model is not None and ev['type']=='teaching':
            protected=ev['speech'][:]
            saved=(cache or{}).get(ev['id'],{})
            _,cache_errors=check_speech(json.dumps({'speech':saved.get('speech')}),protected)
            repeated=any(line in recent_connections for line in saved.get('speech',[])if line not in protected)
            if saved.get('log',{}).get('status')=='generated_protected_teaching'and not cache_errors and not repeated:
                ev['speech']=copy.deepcopy(saved['speech']);log=copy.deepcopy(saved['log']);log['reused_preparation_cache']=True
            else:ev['speech'],log=write_step(result['source_cards']['concept'],ev,model,recent_connections)
            logs.append(log)
            if log['status']=='generated_protected_teaching':cache_entry={'speech':ev['speech'][:],'log':copy.deepcopy(log)}
            recent_connections.extend(line for line in ev['speech']if line not in protected)
            if 'beats'in ev:
                distribute_beats(ev,protected)
        if on_segment:on_segment({'id':ev['id'],'phase':ev['type'],'status':'prepared','attempts_log':[],'cache_entry':cache_entry})
    from .content_quality import review_pair
    quality=review_pair(result['source_cards']['concept'],result['source_cards']['assessment'])
    result.update({'content_quality':{'structural_status':'checked','language_status':'editorially_revised'if result['source_cards']['concept'].get('language_profile')else'legacy_language_review_required','pedagogy_status':'human_review_pending','child_usability_status':'not_observed','automated_review':quality},'prepared':True,'model':getattr(model,'name','authored-card-lines'),'preparation_log':logs,'validation':{'passed':True,'review_required':['Draft curriculum and renderer/input usability require human review.'],'model_fallbacks':[l for l in logs if l['status']!='generated_protected_teaching']}})
    # A player/audio service can prepare every listed utterance before starting.
    bank=[]
    def speech(key,lines):
        for i,line in enumerate(lines):bank.append({'id':key+':'+str(i),'text':line})
    for e in result['events']:speech(e['id'],e['speech'])
    for qid,b in result['branches'].items():
        for s in b['slots']:
            speech(qid+':'+s['id'],[s['prompt']])
            for method,line in s.get('prompt_by_capture_method',{}).items():
                if line!=s['prompt']:speech(qid+':'+s['id']+':mode:'+method,[line])
            for field in ('success_feedback','focus_instruction'):
                if s.get(field):speech(qid+':'+s['id']+':'+field,[s[field]])
            for o in s.get('option_set',{}).get('options',[]):speech(qid+':'+s['id']+':'+o['id'],[o['audio_label']])
        speech(qid+':feedback',list(b['feedback'].values()));speech(qid+':reveal',b['reveal']['speech'])
    for sid,b in result['support'].items():speech(sid+':support',b['speech'])
    for q in result['source_cards']['assessment']['questions']:
        for mode,line in q['delivery'].get('clarification_by_input',{}).items():
            speech(q['id']+':clarification:'+mode,[line])
        for slot in q['delivery']['response_slots']:
            for method,line in slot.get('language_support',{}).get('rephrase_by_capture_method',{}).items():speech(q['id']+':'+slot['id']+':rephrase:'+method,[line])
    speech('communication',['I did not quite hear that. You can try again.','We can try another way, take more time, or have a break.','Would you like more time or a break?',result['source_cards']['assessment']['adaptive_policy']['child_waiting']['thinking_offer']])
    speech('closings',['We can take a break and come back.','We will try again when the picture and controls work.','We can leave this here and come back.','We have finished this practice. We will practise some parts again.','You have finished these questions. We will revisit these ideas another day.'])
    result['audio_preparation']={'status':'manifest_only','cache_key_inputs':['package_key','voice_identity_and_version','audio_engine_version','renderer_version'],'playback_rule':'Resolve audio and visual assets before starting. Never treat a manifest as proof that audio was generated.'}
    result['audio_manifest']=bank
    result['validation']['structural_errors']=validate_prepared(result)
    result['validation']['passed']=not result['validation']['structural_errors']
    if not result['validation']['passed']:raise ValueError('Adaptive script rejected: '+str(result['validation']['structural_errors']))
    result['package_key']=digest(result)
    return result

def validate_prepared(result):
    from .adaptive_teaching import check_speech
    sources=result['source_cards'];expected=compile_lesson(sources['concept'],sources['assessment']);errors=[]
    if result.get('content_key')!=expected['content_key']:errors.append('changed_source_contract')
    for field in ('schema_version','grade','subject','concept_id'):
        if result.get(field)!=expected[field]:errors.append('changed_or_missing_'+field)
    for field in('branches','support','checkpoint_bindings'):
        if result.get(field)!=expected[field]:errors.append('changed_or_missing_'+field)
    events=result.get('events',[])
    if [e['id']for e in events]!=[e['id']for e in expected['events']]:errors.append('changed_teaching_coverage_or_order');return errors
    for e,base in zip(events,expected['events']):
        if {k:v for k,v in e.items()if k not in('speech','beats')}!={k:v for k,v in base.items()if k not in('speech','beats')}:errors.append('changed_visual_actions_or_metadata:'+e['id'])
        if 'beats'in base:
            if len(e.get('beats',[]))!=len(base['beats']):errors.append('changed_beat_coverage:'+e['id'])
            else:
                for beat,b in zip(e['beats'],base['beats']):
                    if {k:v for k,v in beat.items()if k!='speech'}!={k:v for k,v in b.items()if k!='speech'}:errors.append('changed_beat_binding:'+b['id'])
                    _,issues=check_speech(json.dumps({'speech':beat['speech']}),b['speech']);errors.extend(b['id']+':'+x for x in issues)
                if [line for b in e['beats']for line in b['speech']]!=e['speech']:errors.append('flattened_beat_speech_mismatch:'+e['id'])
        _,problems=check_speech(json.dumps({'speech':e['speech']}),base['speech'])
        if e['type']!='teaching'and e['speech']!=base['speech']:problems.append('changed_opening_or_recap')
        errors.extend(e['id']+':'+p for p in problems)
    return errors


def review_markdown(result):
    lines=[f"# Grade {result['grade']} lesson — whole teaching and adaptive branches",'','Teacher review. Only runtime-selected questions/feedback are spoken. Directions in brackets are never spoken.','']
    if result.get('validation',{}).get('model_fallbacks'):lines+=['Preparation note: some model steps were rejected and use authored teaching; see JSON preparation_log.','']
    card=result['source_cards']['assessment'];qs={q['id']:q for q in card['questions']};skills={s['id']:s for s in card['skills']}
    def directions(visuals,actions):
        for i,v in enumerate(visuals):lines.append(('['+('SHOW 'if i==0 else'PREPARE, do not expose before the demonstration: '))+v['asset_id']+': '+v['required_state']+']')
        for a in actions:lines.append('[DEMONSTRATE '+(a if isinstance(a,str)else json.dumps(a,ensure_ascii=False))+']')
        for v in visuals[1:]:lines.append('[SHOW completed linked model '+v['asset_id']+': '+v['required_state']+']')
        if visuals or actions:lines.extend(['[Wait for the visual/action receipt before speaking.]',''])
    def worked_demo(block,stimulus):
        if not block.get('worked_beats'):
            directions(block.get('visual_states',[]),block['actions'])
            lines.extend(block['speech']+[''])
            return
        lines.extend(['[SHOW active worked model: '+json.dumps(stimulus,ensure_ascii=False)+']',''])
        for action,line in zip(block['actions'],block['speech']):
            directions([], [action])
            lines.extend([line,''])
    def question(qid):
        q=qs[qid];b=result['branches'][qid]
        lines.extend(['[SHOW assessment model '+qid+': '+json.dumps(b['stimulus'],ensure_ascii=False)+']','[Wait for the model/control receipt.]',''])
        for slot in b['slots']:
            lines.extend([slot['prompt'],'','[WAIT FOR CHILD — slot '+slot['id']+']',''])
            methods=slot['interaction']['capture_methods'];lines.extend(['[Equivalent response controls: '+', '.join(methods)+'. Drafts and undo are not scored.]',''])
            for method,prompt in slot.get('prompt_by_capture_method',{}).items():lines.extend(['[SELECTED MODE '+method+' — use this wording instead of the base prompt, then wait: '+prompt+']',''])
            for method,prompt in slot.get('language_support',{}).get('rephrase_by_capture_method',{}).items():lines.extend(['[LANGUAGE HELP ONLY in '+method+': '+prompt+']',''])
    for e in result['events']:
        lines+=['## '+e['id']+(' (optional)'if e.get('optional')else''),'']
        if 'beats'in e:
            for beat in e['beats']:
                lines+=['[TEACHING BEAT '+beat['id']+']',''];directions(beat['visual_states'],beat['actions']);lines+=beat['speech']+['']
        else:directions(e.get('visual_states',[]),e.get('actions',[]));lines+=e['speech']+['']
        for b in result['checkpoint_bindings']:
            if b['after_concept_step_id']!=e['id']:continue
            lines+=['[CHECKPOINT '+b['concept_checkpoint_id']+' — controller checks teaching, prerequisites and current evidence.]','']
            for sid in b['eligible_skill_ids']:
                lines+=['[If eligible and entry is selected: '+sid+']',''];question(skills[sid]['entry_node'])
            lines+=['[Follow selected routes in the bank below. Return to teaching only after this checkpoint resolves or waits for later teaching. Never read every branch.]','']
    lines+=['## Conditional assessment bank — all authored nodes','','This is a bank, not a sequential conversation. Each feedback line requires its named response outcome.','']
    for qid,b in result['branches'].items():
        q=qs[qid];lines+=['### '+qid+' — '+q['purpose'],'']
        if q['purpose']=='support':
            support=result['support'][q['skill_id']]
            worked_demo(support,q['stimulus'])
            lines+=['[Record demonstration completion before supported practice.]','']
        question(qid)
        for outcome,text in b['feedback'].items():lines+=['[ONLY IF '+outcome+'] '+text,'']
        for outcome,target in q['routes'].items():
            if outcome=='incomplete':lines+=['[ROUTE incomplete → WAIT_FOR_MISSING_SLOT; source fallback '+target+' is not executed for missing input.]']
            else:lines+=['[ROUTE '+outcome+' → '+target+']']
        lines+=['','[EXPLICIT ACTIVE-ITEM ANSWER REQUEST ONLY — show the approved worked solution, mark assistance; never reveal a future item.]','']
        worked_demo(b['reveal'],q['stimulus'])
    lines+=['## Child-paced communication and final handoff','','[Silence means thinking/unknown, never incorrect. Wait after presentation. Do not interrupt speech/counting/interaction.]','[Clarify gently up to twice; then offer more time, another enabled method, help, skip or break. Wait without repeating offers.]','[Time thresholds offer support/breaks, never mark failure. Help selects the approved support route.]','[The controller alone evaluates evidence, selects routes and produces the verdict. No child outcome is fabricated in this prepared script.]','']
    return '\n'.join(lines)
