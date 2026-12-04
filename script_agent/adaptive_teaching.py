"""Bounded per-step teacher writing. Maths stays in protected authored clauses."""
import json
import re
from .checks import NUMBERS, tone_errors

VERSION='grade1-step-writing-1.0'
CONNECTION_WORDS=set('let lets s us we you your our can will now next then and or but so to at with for of in on it this that these those the a an look watch notice see closely carefully gently slowly together again here ready take closer follow along explore think about as move back attention focus stay keep'.split())
SYSTEM='''You write ONE short teaching step for ONE Grade 1 child. You do not plan a lesson or assess a response.
Return ONLY a JSON object: {"speech": ["sentence", "sentence"]}.
Use EVERY protected line exactly once, unchanged, in the given order. Each protected line must be its own array element.
You may add up to TWO brief, warm connecting sentences (at most 20 extra words total).
Connections must be statements, never questions or tasks. Do not add maths claims, quantities, examples, objects, praise of success, help/feedback, assessment questions, stage directions, headings or metadata.
Use the scoped context to understand the teaching; never read teacher notes aloud. Visuals/actions are handled separately by code.
Make the protected teaching flow naturally. Terms are introduced inside their concrete example, never as a glossary. Keep each protected explanation at its authored visual beat. A simple connecting line can invite attention without asking for an answer. Do not announce what the child has learned or done.'''

def vocabulary_lines(c,step,seen):
    if 'presentation_beats'in step:return []
    context=' '.join(step['suggested_child_facing_lines'])+' '+step['learning_target']+' '+json.dumps(step['visual_states']).replace('_',' ')
    lines=[]
    for item in c.get('vocabulary',[]):
        term=item['term'];pattern=r'\b'+re.escape(term).replace(r'\ ',r'[ _]')+r's?\b'
        if term not in seen and re.search(pattern,context,re.I):
            lines.append(term.capitalize()+' means '+item['child_friendly_meaning'][0].lower()+item['child_friendly_meaning'][1:]);seen.add(term)
    return lines

def request_for_step(c,event,repair_errors=(),previous=None,recent_connections=()):
    step=next(s for s in c['teaching_sequence']if s['id']==event['id'])
    source={x['id']:x for f in('explanations','examples')for x in c[f]}
    body={'step_id':step['id'],'learning_target':step['learning_target'],'protected_lines':event['speech'],
          'presentation_beats':step.get('presentation_beats',[]),'language_profile':c.get('language_profile',{}),
          'visual_states':step['visual_states'],'demonstration_actions':step['demonstration_actions'],
          'essential_connection':step['essential_connection'],'prevent_confusion':step['prevent_confusion'],
          'source_context':[source[r]for r in step['teaching_refs']],
          'avoid_repeating_connections':list(recent_connections),
          'output_example':{'speech':event['speech']}}
    if repair_errors:body.update(repair_errors=list(repair_errors),previous_rejected_output=previous)
    system=SYSTEM.replace('Grade 1 child',f"Grade {c['grade']} child")
    return {'system':system,'prompt':json.dumps(body,ensure_ascii=False),'segment':{'id':step['id']},'repair_errors':list(repair_errors),'max_tokens':700}

def check_speech(raw,protected):
    errors=[]
    try:
        data=json.loads(raw)
        if not isinstance(data,dict)or set(data)!={'speech'}:raise ValueError()
        lines=data['speech']
        if not isinstance(lines,list)or not lines or not all(isinstance(x,str)and x.strip()for x in lines):raise ValueError()
    except (TypeError,ValueError):return None,['invalid_speech_json']
    locations=[]
    for p in protected:
        indices=[i for i,line in enumerate(lines)if line==p]
        if len(indices)!=1:errors.append('changed_missing_or_duplicate_protected_line')
        else:locations.append(indices[0])
    if locations!=sorted(locations):errors.append('changed_teaching_order')
    extra=[line for line in lines if line not in protected]
    source_words=set(re.findall(r'[a-z]+',' '.join(protected).lower()))
    if len(extra)>2 or sum(len(x.split())for x in extra)>20:errors.append('excess_framing')
    for line in extra:
        if not re.search(r'[A-Za-z]',line)or re.search(r"[^A-Za-z\s.,!'’\-]",line):errors.append('unsupported_connection_language_or_symbols')
        if set(re.findall(r'[a-z]+',line.lower()))-source_words-CONNECTION_WORDS:errors.append('unapproved_connection_vocabulary')
        if '?'in line or re.search(r'\b(?:what|which|how many|can you|tell me|say|answer|try|count|choose|draw|show me)\b',line,re.I):errors.append('invented_question_or_task')
        if NUMBERS.search(line):errors.append('invented_quantity')
        if re.search(r'[<>{}\[\]`]|\b(?:asset|widget|expected|rubric|misconception|correct|incorrect|heard|hear|finished|you need help|practise.*later|image file|json)\b',line,re.I):errors.append('feedback_or_metadata_in_teaching')
        if re.search(r'\b(?:is|are|equals?|makes?|means?|has|have|contains?|always|never|whole|parts?|bond|plus|minus|longer|shorter|beads?|fingers?|dots?|cubes?|tens?|sides?|corners?)\b',line,re.I):errors.append('unapproved_factual_framing')
        errors+=tone_errors({'type':'lecture'},line,1)
    return lines,list(dict.fromkeys(errors))

def write_step(c,event,model,recent_connections=()):
    attempts=[];raw=None;errors=[]
    for attempt in range(2):
        request=request_for_step(c,event,errors,raw,recent_connections)
        try:
            raw=model.generate(request);lines,errors=check_speech(raw,event['speech'])
            if lines and any(line in recent_connections for line in lines if line not in event['speech']):errors.append('repeated_connection')
        except (OSError,ValueError,KeyError,TimeoutError):lines=None;errors=['model_call_failed']
        attempts.append({'request':request,'raw_output':raw,'errors':errors[:]})
        if not errors:return lines,{'step_id':event['id'],'status':'generated_protected_teaching','attempts':attempts}
        if 'model_call_failed'in errors:break
    return event['speech'],{'step_id':event['id'],'status':'authored_fallback_model_failure'if 'model_call_failed'in errors else'authored_fallback_invalid_model_output','attempts':attempts}
