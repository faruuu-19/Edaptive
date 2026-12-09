"""Deterministic contract checks and editorial signals, never a readability certificate."""
import re
POLICY='young-learners-eal-1.0'
PROFILE={'policy_id':POLICY,'supported_grade':1,'language':'English','sentence_word_review_threshold':18,'not_a_developmental_norm':True}
GRADE2_PROFILE={**PROFILE,'supported_grade':2,'sentence_word_review_threshold':18,'profile_id':'grade2-math-eal-1.0'}
GRADE3_PROFILE={**PROFILE,'supported_grade':3,'sentence_word_review_threshold':20,'profile_id':'grade3-math-eal-1.0'}
GRADE4_PROFILE={**PROFILE,'supported_grade':4,'sentence_word_review_threshold':20,'profile_id':'grade4-math-eal-1.0'}
GRADE5_PROFILE={**PROFILE,'supported_grade':5,'sentence_word_review_threshold':20,'profile_id':'grade5-math-eal-1.0'}
MATH_PROFILES={2:GRADE2_PROFILE,3:GRADE3_PROFILE,4:GRADE4_PROFILE,5:GRADE5_PROFILE}
UNHELPFUL=re.compile(r'what (?:did|do) you learn|next 1 numbers|keep the parts you finished|that helps me choose|\btwo here\b',re.I)

def review_pair(c,a):
    errors=[];signals=[]
    grade=c.get('grade')
    math_profile=MATH_PROFILES.get(grade) if c.get('script_agent_brief',{}).get('format_version')=='math-adaptive-teaching-1.0' else None
    if not math_profile and (grade!=1 or c.get('card_version',0)<3):return {'errors':[],'editorial_signals':[],'scope':'legacy contract; no EAL certification'}
    profile=math_profile or PROFILE
    if c.get('language_profile',{}).get('policy_id')!=POLICY or a.get('language_profile',{}).get('policy_id')!=POLICY:errors.append('language_policy_missing')
    if not c.get('prior_learning'):errors.append('readiness_requirements_missing')
    if math_profile and any(item.get('language_profile')!=profile for item in (c,a)):errors.append(f'grade{grade}_profile_missing')
    for step in c['teaching_sequence']:
        beats=step.get('presentation_beats',[])
        for beat in beats:
            if not beat.get('visual_states')or not beat.get('actions'):errors.append('ungrounded_teaching_beat:'+beat['id'])
            for line in beat['speech']:
                if '?'in line:errors.append('learner_question_in_teaching:'+beat['id'])
                if UNHELPFUL.search(line):errors.append('unhelpful_teaching_language:'+beat['id'])
                # A sentence-level signal needs human judgement, not automatic rewriting.
                for sentence in re.split(r'[.!?]+',line):
                    if len(sentence.split())>profile['sentence_word_review_threshold']:signals.append({'source':beat['id'],'signal':'long_sentence_review','text':sentence.strip()})
    for q in a['questions']:
        if not q.get('measurement_contract'):errors.append('measurement_scope_missing:'+q['id'])
        if not q.get('worked_solution')or q['worked_solution'].get('expected_by_slot')!={s['id']:s['expected']for s in q['delivery']['response_slots']}:errors.append('worked_solution_mismatch:'+q['id'])
        if q['routes']['incomplete']!='WAIT_FOR_MISSING_SLOT':errors.append('missing_input_not_waiting:'+q['id'])
        for s in q['delivery']['response_slots']:
            if math_profile or a.get('card_version',0)>=6:
                support=s.get('language_support',{})
                if support.get('effect')!='communication_scaffold_only'or set(support.get('rephrase_by_capture_method',{}))!=set(s['interaction']['capture_methods']):errors.append('language_rephrase_contract_missing:'+q['id']+':'+s['id'])
            if UNHELPFUL.search(s['prompt']):errors.append('unhelpful_question_language:'+q['id']+':'+s['id'])
            if set(s.get('prompt_by_capture_method',{}))!=set(s['interaction']['capture_methods']):errors.append('capture_prompt_mismatch:'+q['id']+':'+s['id'])
            if not s.get('focus_instruction')or not s.get('success_feedback'):errors.append('slot_feedback_missing:'+q['id']+':'+s['id'])
            for method,prompt in s.get('prompt_by_capture_method',{}).items():
                if method in('sequence_tiles','number_tiles','select_two_groups')and re.search(r'\b(?:say|tell me)\b',prompt,re.I):errors.append('speech_required_by_visual_control:'+q['id'])
                if len(prompt.split())>26:signals.append({'source':q['id']+':'+s['id'],'signal':'long_instruction_review','text':prompt})
        for text in q['feedback'].values():
            if UNHELPFUL.search(text):errors.append('unhelpful_feedback:'+q['id'])
        # If a numeric misconception signature is meaningful, the choice mode
        # must allow that response too (not hide it behind an unavailable mode).
        for signature in q['rubric']['misconception_signatures']:
            for sid,value in signature['slot_values'].items():
                slot=next(s for s in q['delivery']['response_slots']if s['id']==sid)
                if slot['response_type']=='number'and 'option_set'in slot and value not in[o['canonical_response']for o in slot['option_set']['options']]:errors.append('signature_not_selectable:'+q['id']+':'+sid)
    return {'errors':errors,'editorial_signals':signals,'scope':'Automated structural/content checks; no claim about comprehension, reading age or educational effectiveness.'}
