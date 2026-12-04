"""Player boundary for prepared adaptive packages. One acknowledged turn at a time.

Persist snapshot() before playing the next turn. Player events must contain the
returned session/turn/question/slot/stimulus identity and a unique event_id.
The host supplies trusted render/action/audio receipts and captured input states.
"""
from __future__ import annotations
import copy
import json
import math
import os
import re
import tempfile
from pathlib import Path
from .adaptive import ADAPTIVE_SCHEMAS,digest,validate_pair,implementation_key,validate_prepared
from .adaptive_session import Session,fingerprint
from .public_events import public_event_result

PENDING_PREREQUISITE_FOLLOWUPS={'waiting_for_prerequisite_evidence','prerequisite_followup_ready'}
DEFERRED_REVISION_STATUSES={'revision_deferred_by_priority_limit','revision_source_unavailable'}


def _event_issue(event):
    """Bound the JSON host boundary before looking up methods or mutating state."""
    if not isinstance(event,dict):return 'event_object_required'
    pending=[(event,0)];size=0;nodes=0
    while pending:
        value,depth=pending.pop();nodes+=1
        if depth>16 or nodes>8192:return 'event_too_large_or_deep'
        if isinstance(value,dict):
            if len(value)>8192:return 'event_too_large_or_deep'
            if not all(isinstance(k,str)for k in value):return 'invalid_event_json'
            size+=sum(len(k)for k in value)
            pending.extend((v,depth+1)for v in value.values())
        elif isinstance(value,list):
            if len(value)>8192:return 'event_too_large_or_deep'
            pending.extend((v,depth+1)for v in value)
        elif isinstance(value,str):size+=len(value)
        elif type(value)is float:
            if not math.isfinite(value):return 'invalid_event_json'
        elif type(value)is int:
            if value.bit_length()>4096:return 'event_too_large_or_deep'
        elif value is not None and type(value)is not bool:return 'invalid_event_json'
        if size>65536:return 'event_too_large_or_deep'
    for key in('type','session_id','turn_id','question_id','slot_id','stimulus_fingerprint','event_id','capture_method','utterance','help_kind'):
        if key in event and not isinstance(event[key],str):return 'invalid_event_field'
    for key in('submitted','child_busy'):
        if key in event and type(event[key])is not bool:return 'invalid_event_field'
    return None

class LessonPlayer:
    def __init__(self,package,session_id,*,capture_methods,renderer_available,include_optional=False,student_id=None):
        if package.get('schema_version') not in ADAPTIVE_SCHEMAS or not package.get('prepared'):raise ValueError('A prepared adaptive package is required')
        if package.get('implementation_key')!=implementation_key():raise ValueError('Adaptive implementation changed; prepare the package again')
        check=copy.deepcopy(package);key=check.pop('package_key',None)
        if key!=digest(check):raise ValueError('Prepared package hash mismatch')
        errors=validate_prepared(package)
        if errors:raise ValueError('Invalid prepared structure: '+str(errors))
        self.package=copy.deepcopy(package);self.concept=self.package['source_cards']['concept'];self.card=self.package['source_cards']['assessment'];validate_pair(self.concept,self.card)
        self.core=Session(self.card,session_id,renderer_ready=renderer_available,available_capture_methods=capture_methods,include_optional=include_optional)
        self.student_id=student_id;self.position=0;self.teaching_beat_index=0;self.serial=0;self.current=None;self.delivered=False;self.slot=0;self.selected_capture_methods={};self.language_requests={};self.support_done=set();self.queue=[];self.received=set();self.finished=False;self.revisions=[];self.revision_index=0;self.revision_reports=[]

    def _turn(self,kind,**fields):
        self.serial+=1
        if fields.get('worked_beats'):
            sequence=[{'op':'render_stimulus','stimulus':fields['stimulus']}]
            for action,line in zip(fields['actions'],fields['speech']):
                sequence.extend([{'op':'demonstrate','action':action},{'op':'speak','lines':[line]}])
            fields['presentation_sequence']=sequence
        elif fields.get('visual_states'):
            visuals=fields['visual_states']
            fields['presentation_sequence']=[{'op':'show','state':visuals[0]}]+[{'op':'prepare_hidden','state':v}for v in visuals[1:]]+[{'op':'demonstrate','action':a}for a in fields.get('actions',[])]+[{'op':'show_completed_linked_model','state':v}for v in visuals[1:]]+[{'op':'speak','lines':fields.get('speech',[])}]
        elif fields.get('stimulus'):
            fields['presentation_sequence']=[{'op':'render_stimulus','stimulus':fields['stimulus']}]+[{'op':'demonstrate','action':a}for a in fields.get('actions',[])]+[{'op':'speak','lines':fields.get('speech',[])}]
        self.current={'type':kind,'session_id':self.core.session_id,'turn_id':str(self.serial),**fields};self.delivered=False
        return copy.deepcopy(self.current)

    def next_turn(self):
        if self.core.status in('paused','blocked_access')or self.finished:return None
        if self.current is not None:return copy.deepcopy(self.current)
        if self.queue:
            ev=self.queue.pop(0);return self._turn(**ev)
        if self.revision_index<len(self.revisions):
            child=self.revisions[self.revision_index];turn=child.next_turn()
            if turn is not None:return {'type':'revision','revision_index':self.revision_index,'turn':turn}
            if not child.finished:
                return {'type':'revision_wait','revision_index':self.revision_index,'status':child.core.status}
            report=child.verdict()
            self.revision_reports.append(report)
            self._schedule_unblocked_followups([child.package], report)
            if child.card['assessment_card_id']==self.card['assessment_card_id']:self.core.seen.update(child.core.seen)
            self.revision_index+=1;return self.next_turn()
        qid=self.core.active
        if qid:
            q=self.core.questions[qid];sid=q['skill_id']
            if q['purpose']=='support'and qid not in self.support_done:
                return self._turn('support',question_id=qid,**copy.deepcopy(self.package['support'][sid]))
            slots=q['delivery']['response_slots']
            self.slot=next((i for i,s in enumerate(slots)if s['id']not in self.core.pending),min(self.slot,len(slots)-1))
            s=slots[self.slot];public={k:copy.deepcopy(s[k])for k in('id','prompt','response_type','interaction')}
            public['interaction']['capture_methods']=[m for m in s['interaction']['capture_methods']if m in self.core.capture_methods]
            default=public['interaction']['capture_methods'][0]
            if q['purpose']in('verify','transfer','verify_after_support')and self.card.get('evidence_policy',{}).get('prefer_constructed_verification')and'build_answer_quantity'in public['interaction']['capture_methods']:default='build_answer_quantity'
            public['interaction']['preferred']=self.selected_capture_methods.get(qid+':'+s['id'],default)
            if 'prompt_by_capture_method'in s:
                public['prompt_by_capture_method']={m:s['prompt_by_capture_method'][m]for m in public['interaction']['capture_methods']}
            if 'option_set'in s and public['interaction']['preferred']in('number_tiles','picture_or_word_choice'):
                o=s['option_set'];public['options']=[{k:v for k,v in next(x for x in o['options']if x['id']==oid).items()if k in('id','label','audio_label')}for oid in o['display_order']]
            return self._turn('question',question_id=qid,slot_id=s['id'],stimulus_fingerprint=fingerprint(q),stimulus=copy.deepcopy(q['stimulus']),speech=[s.get('prompt_by_capture_method',{}).get(public['interaction']['preferred'],s['prompt'])],control=public)
        if self.core.reason in('budget_exhausted','unexpected_event','unexpected_route'):
            return self._turn('closing',speech=[self.core.verdict()['child_facing_closing']])
        events=self.package['events']
        while self.position<len(events):
            e=events[self.position]
            if e.get('optional')and not self.core.include_optional:self.position+=1;continue
            if e['type']=='teaching'and not self.core.renderer_ready:
                self.core.status='blocked_access';self.core.reason='teaching_visual_unavailable';return None
            if 'beats'in e:
                beat=e['beats'][self.teaching_beat_index];last=self.teaching_beat_index==len(e['beats'])-1
                return self._turn('teaching'if last else'teaching_beat',event_id=e['id'],beat_id=beat['id'],**{k:copy.deepcopy(beat[k])for k in('speech','visual_states','actions')})
            return self._turn(e['type'],event_id=e['id'],**{k:copy.deepcopy(e[k])for k in('speech','visual_states','actions')if k in e})
        return self._turn('closing',speech=[self.core.verdict()['child_facing_closing']])

    def acknowledge(self,session_id,turn_id,*,audio_finished,visual_ready=False,actions_finished=False):
        if any(type(v)is not bool for v in(audio_finished,visual_ready,actions_finished)):return {'input_issue':'invalid_presentation_receipt'}
        if self.revision_index<len(self.revisions):
            return self.revisions[self.revision_index].acknowledge(session_id,turn_id,audio_finished=audio_finished,visual_ready=visual_ready,actions_finished=actions_finished)
        t=self.current
        if self.core.status in('paused','blocked_access')or not t or session_id!=self.core.session_id or turn_id!=t['turn_id']:return {'ignored':'inactive_turn'}
        if self.delivered:return {'ignored':'duplicate_receipt'}
        if not audio_finished or((t['type']in('teaching','teaching_beat','support','question','reveal')or t.get('stimulus'))and not visual_ready)or(t.get('actions')and not actions_finished):return {'await_presentation':True}
        self.delivered=True
        if t['type']=='question':
            self.core.mark_ready(demonstration_completed=t['question_id']in self.support_done)
            return {'wait_for_child':True}
        self.current=None
        if t['type']=='support' or t.get('covered_support_id'):
            q=self.core.questions[t.get('covered_support_id') or t['question_id']]
            self.support_done.add(q['id'])
            # Some older cards use the exact entry model as their support item.
            # Deliver the explanation once, then check a different model.
            if any(item['skill_id']==q['skill_id'] and item['purpose']!='support' and fingerprint(item)==fingerprint(q)
                   for item in self.core.questions.values()):
                sid=q['skill_id'];state=self.core.states[sid]
                self.core.remediated.add(sid)
                self.core.seen.add(fingerprint(q))
                state['revision_epoch']+=1
                state['current_epoch_correct']=[]
                target=self.core.skill_map[sid]['nodes']['transfer']
                if self.core.allowed_skills is not None:
                    fresh=[item for item in self.core.questions.values()
                           if item['skill_id']==sid and fingerprint(item) not in self.core.seen]
                    if not any(item['purpose']=='transfer' for item in fresh):
                        # In later revision, an unused verification item can check the
                        # same skill when the ordinary transfer was already answered.
                        target=next((item['id'] for item in fresh
                                     if item['purpose'] in ('verify','verify_after_support')),target)
                self.core.enter(target)
        elif t['type']=='teaching_beat':self.teaching_beat_index+=1
        elif t['type']in('opening','teaching','recap'):
            self.position+=1;self.teaching_beat_index=0
            if t['type']=='teaching':self.core.taught.add(t['event_id']);self.core.next()
        elif t['type']=='closing':self.finished=True
        return {'acknowledged':True}

    def handle(self,event):
        issue=_event_issue(event)
        if issue:return {'input_issue':issue}
        return public_event_result(self._handle(copy.deepcopy(event)))

    def _handle(self,event):
        """Validate identity before touching either learner evidence or routing."""
        if self.revision_index<len(self.revisions):return self.revisions[self.revision_index].handle(event)
        t=self.current
        if not t or event.get('session_id')!=self.core.session_id or event.get('turn_id')!=t['turn_id']:return {'ignored':'stale_turn'}
        eid=event.get('event_id')
        if not isinstance(eid,str)or not eid:return {'ignored':'missing_event_id'}
        if eid in self.received:return {'ignored':'duplicate_event'}
        name=event.get('type')
        if name in('pause','stop','input_failure','visual_failure'):
            self.received.add(eid);self.core.status='paused'if name in('pause','stop')else'blocked_access';self.core.reason='child_requested_pause'if self.core.status=='paused'else name;return {'status':self.core.status}
        if self.core.status in('paused','blocked_access')or not self.delivered:return {'ignored':'not_ready'}
        if t['type']!='question':return {'ignored':'not_question_turn'}
        if any(event.get(k)!=t.get(k)for k in('question_id','slot_id','stimulus_fingerprint')):return {'ignored':'stale_question_or_slot'}
        q=self.core.questions[t['question_id']]
        phrase=str(event.get('utterance','')).lower().strip(' .?!')
        meaning=re.fullmatch(r'what does ([a-z][a-z -]{0,30}) mean',phrase)
        if name=='help'and((meaning and meaning[1]in t['speech'][0].lower())or event.get('help_kind')=='language'or phrase in('what does this question mean','please repeat the question','say it again','can you say it again',"i don't understand the question")):
            name='language_help'
        if name in('language_help','repeat_prompt','rephrase_prompt'):
            slot=next(s for s in q['delivery']['response_slots']if s['id']==t['slot_id']);key=q['id']+':'+slot['id']
            count=self.language_requests.get(key,0)
            self.received.add(eid)
            if count>=3:return {'wait_for_choice':True,'mathematical_penalty':False}
            if count>=2:
                self.language_requests[key]=3;self.core.choices_offered=True
                return {'offer_choices':['another_way','more_time','help','skip_for_now','break'],'say':'We can try another way or take a break.','mathematical_penalty':False}
            method=t['control']['interaction']['preferred'];support=slot.get('language_support',{})
            line=t['speech'][0]if name=='repeat_prompt'else support.get('rephrase_by_capture_method',{}).get(method,t['speech'][0])
            self.language_requests[key]=count+1
            self.core.communication_events.append({'question_id':q['id'],'slot_id':slot['id'],'event':'language_help','kind':name,'no_math_penalty':True,'mathematical_hint':False})
            self.current=None
            turn=self.next_turn();self.current['speech']=[line]
            if self.current.get('presentation_sequence'):self.current['presentation_sequence'][-1]['lines']=[line]
            return {'language_support':True,'mathematical_penalty':False}
        if name in('select_capture_method','another_way')and event.get('capture_method'):
            method=event['capture_method'];slot=next(s for s in q['delivery']['response_slots']if s['id']==t['slot_id'])
            if method not in self.core.capture_methods or method not in slot['interaction']['capture_methods']:return {'ignored':'unsupported_capture_method'}
            self.core.event('another_way');self.selected_capture_methods[q['id']+':'+slot['id']]=method
            self.received.add(eid);self.current=None;return {'method_changed':method,'mathematical_penalty':False}
        if name=='tick':
            elapsed=event.get('elapsed_seconds');idle=event.get('idle_seconds',0)
            if any(type(v)not in(int,float)or(type(v)is float and not math.isfinite(v))or v<0 for v in(elapsed,idle)):return {'input_issue':'invalid_clock'}
            if elapsed<self.core.elapsed_seconds:return {'ignored':'stale_clock'}
            result=self.core.tick(elapsed,idle,event.get('child_busy',False));self.received.add(eid);return result
        if name=='submit':
            if not event.get('submitted',False):return {'draft_only':True}
            result=self.core.submit_interaction(q['id'],t['slot_id'],event.get('capture_method'),event.get('payload'),eid,True)
            if isinstance(result,dict)and 'ignored'in result:return result
        elif name in('silence','unclear','off_topic','child_activity','more_time','continue','another_way','help','answer_requested','skip_for_now','break'):
            result=self.core.event(name)
        else:return {'ignored':'unknown_event'}
        self.received.add(eid)
        if name=='answer_requested':
            support=self.core.questions.get(self.core.active)
            same_model=(support and support['purpose']=='support' and support['id'] not in self.support_done
                        and support['skill_id']==q['skill_id']
                        and fingerprint(support)==fingerprint(q)
                        and self.package['branches'][q['id']]['reveal']==self.package['branches'][support['id']]['reveal'])
            self.queue.append({'kind':'reveal',**copy.deepcopy(self.package['branches'][q['id']]['reveal']),
                               'question_id':q['id'],'stimulus':copy.deepcopy(q['stimulus']),
                               **({'covered_support_id':support['id']} if same_model else {})})
        scored=next((e for e in reversed(self.core.events)if e['item_id']==q['id']and 'slot_result'in e),None)
        changed=self.core.active!=q['id']or self.core.status in('paused','blocked_access')
        # Exact authored feedback is played before the next node, never all branches.
        if changed:
            self.current=None;self.slot=0
            if scored:
                if scored['outcome']=='partial'and 'feedback_policy'in q:
                    slots={s['id']:s for s in q['delivery']['response_slots']}
                    lines=[slots[sid]['success_feedback']for sid in scored['slot_result']['correct_slots']]
                    lines +=[slots[sid]['focus_instruction']for sid in scored['slot_result']['incorrect_slots'][:1]]
                else:lines=[q['feedback'][scored['outcome']]]
                self.queue.append({'kind':'feedback','speech':lines,'stimulus':copy.deepcopy(q['stimulus'])})
        elif name=='submit'and t['slot_id']in self.core.pending and isinstance(result,dict)and 'await_slots'in result:
            self.current=None;self.slot+=1
        return result

    def verdict(self):
        report=self.core.verdict();report['source_pair_key']=self.package['content_key'];report['student_id']=self.student_id;report['lesson_finished']=self.finished;report['report_kind']='final'if self.finished or self.core.status in('paused','blocked_access')or self.core.reason=='budget_exhausted'else'progress';report['revision_reports']=copy.deepcopy(self.revision_reports)
        if self.revision_index<len(self.revisions):
            child=self.revisions[self.revision_index].verdict();report['active_revision_report']=child
            if child['status']in('paused','blocked_access'):
                report['assessment_status']=report['status'];report['status']=child['status'];report['report_kind']='final'
        return report

    def snapshot(self):
        return copy.deepcopy({'schema_version':self.package['schema_version']+'-state','package_key':self.package['package_key'],'student_id':self.student_id,'core':self.core.verdict(),'position':self.position,'teaching_beat_index':self.teaching_beat_index,'serial':self.serial,'current':self.current,'delivered':self.delivered,'slot':self.slot,'selected_capture_methods':self.selected_capture_methods,'language_requests':self.language_requests,'support_done':sorted(self.support_done),'queue':self.queue,'received':sorted(self.received),'finished':self.finished,'revision_index':self.revision_index,'revision_reports':self.revision_reports,'revisions':[{'package':r.package,'state':r.snapshot()}for r in self.revisions]})

    def save(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        # Unique temporary files prevent parallel saves from truncating one
        # another. Hosts must still serialize updates to the same session.
        fd,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf-8')as stream:
                json.dump(self.snapshot(),stream,indent=2,allow_nan=False);stream.write('\n');stream.flush();os.fsync(stream.fileno())
            Path(name).replace(path)
        finally:
            Path(name).unlink(missing_ok=True)

    @classmethod
    def restore(cls,package,state,*,session_id,student_id=None):
        if state.get('schema_version')!=package.get('schema_version','')+'-state':raise ValueError('Unsupported player state schema')
        if state['package_key']!=package['package_key']or state['core']['student_session_id']!=session_id or state['student_id']!=student_id:raise ValueError('Session, student or package mismatch')
        r=state['core']['resume_state'];obj=cls(package,session_id,capture_methods=r['available_capture_methods'],renderer_available=r['renderer_ready'],student_id=student_id,include_optional=r['include_optional'])
        # Session.resume disallows completed assessment; lecture recap may still remain.
        report=copy.deepcopy(state['core']);status=report['status'];reason=report['stop_reason'];report['status']='incomplete'
        obj.core=Session.resume(obj.card,report);obj.core.status=status;obj.core.reason=reason
        for k in('position','teaching_beat_index','serial','current','delivered','slot','selected_capture_methods','language_requests','queue','finished','revision_index','revision_reports'):setattr(obj,k,copy.deepcopy(state[k]))
        obj.support_done=set(state['support_done']);obj.received=set(state['received'])
        obj.revisions=[cls.restore(x['package'],x['state'],session_id=x['state']['core']['student_session_id'],student_id=student_id)for x in state['revisions']]
        return obj

    def resume_after_pause(self):
        if self.revision_index<len(self.revisions):return self.revisions[self.revision_index].resume_after_pause()
        if self.core.status!='paused':raise ValueError('Only a paused session can continue')
        self.core.status='incomplete';self.core.reason='assessment_in_progress'if self.core.active else'awaiting_teaching'
        # Replay the active presentation with a new identity; old delayed input is stale.
        self.current=None;self.delivered=False

    def resume_after_visual_failure(self):
        if self.revision_index<len(self.revisions):
            return self.revisions[self.revision_index].resume_after_visual_failure()
        if self.core.status!='blocked_access' or self.core.reason!='visual_failure':
            return False
        self.core.status='incomplete'
        self.core.reason='assessment_in_progress' if self.core.active else 'awaiting_teaching'
        self.current=None;self.delivered=False
        return True

    def add_prior_revision(self,report,*,student_id,revision_bundles=()):
        """Schedule at most two evidence-backed targets before this lesson.

        Bundles are prepared packages, never arbitrary diagnosis-to-speech prompts.
        Missing sources remain explicit unresolved handoffs. No old answers reused
        as fresh checks; the prior stimulus history carries into the new session.
        """
        if self.position or self.current or self.revisions:raise ValueError('Attach prior evidence before starting playback')
        if not student_id or student_id!=self.student_id or report.get('student_id')!=student_id:raise ValueError('Prior student identity mismatch')
        if report.get('report_kind')!='final':raise ValueError('Prior evidence must be a final exit report')
        # Pending stronger-evidence requests are private handoffs, not completed
        # revisions. Preserve them when the next lesson covers another concept.
        existing={(r.get('source_card_id'),r.get('skill_id'))for r in self.revision_reports}
        for item in report.get('revision_reports',[]):
            key=(item.get('source_card_id'),item.get('skill_id'))
            carry=item.get('status')=='evidence_followup_requires_authored_task' or (
                item.get('status') in PENDING_PREREQUISITE_FOLLOWUPS and item.get('source_pair_key'))
            if carry and key not in existing:
                self.revision_reports.append(copy.deepcopy(item));existing.add(key)
        pending=[]
        active=report.get('active_revision_report')
        if active:pending.append((active,None))
        for item in report.get('revision_reports',[]):
            if item.get('status') in DEFERRED_REVISION_STATUSES and item.get('source_report'):
                pending.append((item['source_report'],item.get('target_skill_ids')))
            elif item.get('report_kind')=='final' and any(t.get('action')!='later_retrieval' for t in item.get('next_script_revision_plan',[])):
                pending.append((item,None))
        pending.append((report,None));seen=set()
        bundles=[self.package,*revision_bundles]
        for source_report,target_ids in pending:
            identity=(source_report.get('student_session_id'),source_report.get('assessment_card_id'),tuple(target_ids or ()))
            if identity in seen:continue
            seen.add(identity)
            self._add_prior_report(source_report,student_id=student_id,packages=bundles,target_ids=target_ids)
        self._schedule_unblocked_followups(bundles)

    def _defer_revision(self, report, status, target_ids):
        # Retain the versioned evidence needed to rebuild the requested work.
        source={key:value for key,value in report.items() if key not in ('revision_reports','active_revision_report')}
        self.revision_reports.append({'status':status,'assessment_card_id':report['assessment_card_id'],
                                      'source_report':copy.deepcopy(source),'target_skill_ids':target_ids})

    def _schedule_unblocked_followups(self, packages, completed=None):
        """Recheck already-taught skills after their missing prerequisites clear."""
        passed={'consistent_independent_evidence','independent_after_revision'}
        for pending in self.revision_reports:
            if completed and pending.get('followup_session_id')==completed['student_session_id']:
                recovered=any(s['skill_id']==pending['skill_id'] and s['state'] in passed for s in completed['skills'])
                pending['status']='prerequisite_followup_completed' if recovered else 'prerequisite_followup_attempted'
            if pending.get('status') not in PENDING_PREREQUISITE_FOLLOWUPS:
                continue
            if completed and (pending['source_card_id'],pending['source_pair_key'])==(completed['assessment_card_id'],completed['source_pair_key']):
                confirmed={skill['skill_id'] for skill in completed['skills'] if skill['state'] in passed}
                pending['prerequisite_skill_ids']=[sid for sid in pending['prerequisite_skill_ids'] if sid not in confirmed]
                pending['seen_fingerprints']=sorted(set(pending['seen_fingerprints'])|set(completed['resume_state']['seen_fingerprints']))
            if pending['prerequisite_skill_ids']:
                continue
            pending['status']='prerequisite_followup_ready'
            if len(self.revisions)>=2:
                continue
            source=next((package for package in packages
                         if package['content_key']==pending['source_pair_key']
                         and package['source_cards']['assessment']['assessment_card_id']==pending['source_card_id']),None)
            if source is None:
                continue
            child=self._revision_player(source)
            sid=pending['skill_id']
            skill=child.core.skill_map[sid]
            child.core.allowed_skills={sid}
            child.core.taught={skill['concept_step_ref']}
            child.core.seen=set(pending['seen_fingerprints'])
            for prerequisite in skill['prerequisite_skill_ids']:
                child.core.states[prerequisite]['state']='consistent_independent_evidence'
            child.core.enter(skill['entry_node'])
            if child.core.status=='blocked_access':
                continue
            pending['status']='prerequisite_followup_scheduled'
            pending['followup_session_id']=child.core.session_id
            self.revisions.append(child)

    def _revision_player(self, source):
        child=LessonPlayer(source,self.core.session_id+':revision:'+str(len(self.revisions)),
                           capture_methods=sorted(self.core.capture_methods),renderer_available=self.core.renderer_ready,student_id=self.student_id)
        child.position=len(source['events'])
        return child

    def _add_prior_report(self,report,*,student_id,packages,target_ids):
        if not student_id or student_id!=self.student_id or report.get('student_id')!=student_id:raise ValueError('Prior student identity mismatch')
        if report.get('report_kind')!='final':raise ValueError('Prior evidence must be a final or paused exit report')
        source=next((p for p in packages if p['source_cards']['assessment']['assessment_card_id']==report.get('assessment_card_id')),None)
        if source is None:
            self._defer_revision(report,'revision_source_unavailable',target_ids)
            return
        card=source['source_cards']['assessment'];concept=source['source_cards']['concept']
        if report.get('source_pair_key')!=source['content_key']or report.get('assessment_fingerprint')!=hashlib_sha_card(card)or report.get('assessment_card_version')!=card['card_version']or report.get('concept_version')!=concept['card_version']:raise ValueError('Prior content fingerprint/version mismatch')
        prior=Session.resume(card,{**copy.deepcopy(report),'status':'incomplete'})
        for followup in prior.verdict().get('evidence_followups',[]):
            if followup['status']=='waiting_for_prerequisite_evidence':
                if not any(r.get('source_card_id')==card['assessment_card_id'] and r.get('skill_id')==followup['skill_id']
                           and r.get('status') in PENDING_PREREQUISITE_FOLLOWUPS|{'prerequisite_followup_scheduled'}
                           for r in self.revision_reports):
                    self.revision_reports.append({**copy.deepcopy(followup),'source_pair_key':source['content_key'],
                                                  'seen_fingerprints':sorted(prior.seen)})
            else:
                self.revision_reports.append({**copy.deepcopy(followup),'status':'evidence_followup_requires_authored_task'})
        if card['assessment_card_id']==self.card['assessment_card_id']:self.core.seen.update(prior.seen)
        # Recompute plans from the evidence; do not trust edited diagnosis/plan text.
        authoritative=prior.verdict()['next_script_revision_plan']
        targets=[target for target in authoritative if target_ids is None or target['skill_id'] in target_ids]
        for index,target in enumerate(targets):
            if len(self.revisions)>=2:
                self._defer_revision(report,'revision_deferred_by_priority_limit',[t['skill_id'] for t in targets[index:]])
                break
            if target['action']=='later_retrieval':
                self.revision_reports.append({'status':'later_retrieval_scheduled','skill_id':target['skill_id']});continue
            child=self._revision_player(source)
            sid=target['skill_id'];skill=child.core.skill_map[sid];child.core.allowed_skills={sid};child.core.taught=set(target['concept_step_refs']);child.core.seen=set(prior.seen)
            unresolved=[p for p in skill['prerequisite_skill_ids']if prior.states[p]['state']not in('consistent_independent_evidence','independent_after_revision')]
            if unresolved:
                child.core.end_skill(sid,'blocked_prerequisite','prior_prerequisite_evidence_missing')
            else:
                for prerequisite in skill['prerequisite_skill_ids']:
                    child.core.states[prerequisite]['state']=prior.states[prerequisite]['state']
                purpose={'focused_revision':'support','fresh_verification':'verify','fresh_diagnostic_when_accessible':'diagnostic'}[target['action']]
                child.core.enter(skill['nodes'][purpose])
            self.revisions.append(child)


def hashlib_sha_card(card):
    # Match the assessment evidence schema's canonical fingerprint exactly.
    import hashlib
    return hashlib.sha256(json.dumps(card,sort_keys=True).encode()).hexdigest()
