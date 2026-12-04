#!/usr/bin/env python3
"""Advance a prepared adaptive lesson one durable player event at a time.

The rendering/audio/input host is responsible for truthful receipts. This CLI is
an adapter and review tool, not a browser UI or a speech-recognition service.
"""
import argparse
import hashlib
import json
from pathlib import Path
from script_agent import LessonPlayer
from script_agent.adaptive_runtime import DEFERRED_REVISION_STATUSES, PENDING_PREREQUISITE_FOLLOWUPS

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package');p.add_argument('--session-id',required=True);p.add_argument('--student-id',required=True)
    storage=p.add_mutually_exclusive_group(required=True)
    storage.add_argument('--state',help='Explicit state file for standalone playback')
    storage.add_argument('--course',help='JSON array of prepared package paths in lesson order')
    p.add_argument('--capture-method',action='append')
    p.add_argument('--reviewer-id',action='append',help='Trusted English reviewer in this host session')
    p.add_argument('--available-audio',action='append',help='Approved English audio ID available to the host')
    p.add_argument('--recover',action='store_true',help='Refresh trusted English capabilities and retry a blocked turn')
    p.add_argument('--readiness-package',help='Trusted English package that supplied prerequisite evidence')
    p.add_argument('--readiness-verdict',help='Final prerequisite verdict for this learner')
    p.add_argument('--review-request',metavar='REVIEWER_ID',help='Include the private request for a trusted reviewer')
    p.add_argument('--renderer-available',action='store_true');p.add_argument('--include-optional',action='store_true');p.add_argument('--resume',action='store_true')
    actions=p.add_mutually_exclusive_group();actions.add_argument('--event',help='JSON event from the active input control');actions.add_argument('--receipt',help='JSON audio/visual/action completion receipt')
    args=p.parse_args()
    try:return advance(args)
    except (OSError,ValueError,TypeError,KeyError,IndexError)as exc:
        p.exit(2,'Lesson could not advance: '+str(exc)+'\n')

def advance(args):
    package_path=Path(args.package).resolve()
    package=json.loads(package_path.read_text())
    if package.get("schema_version") == "science-adaptive-script-1.0":
        return advance_science(args, package_path, package)
    player_type=LessonPlayer
    capabilities={}
    english=package.get("schema_version")=="english-adaptive-script-1.0"
    if english:
        from script_agent.english_runtime import EnglishLessonPlayer
        player_type=EnglishLessonPlayer
        capabilities={"reviewer_ids":args.reviewer_id or [],"available_audio":args.available_audio or []}
    if not english and any((args.recover, args.readiness_package, args.readiness_verdict, args.review_request)):
        raise ValueError("Recovery, prerequisite evidence, and reviewer requests require an English package")
    if bool(args.readiness_package) != bool(args.readiness_verdict):
        raise ValueError("Supply both the prerequisite package and its final verdict")
    course=[]
    if args.course:
        manifest=Path(args.course).resolve()
        entries=json.loads(manifest.read_text())
        if not isinstance(entries,list) or not all(isinstance(entry,str) and entry for entry in entries):
            raise ValueError('Course must be an ordered JSON array of package paths')
        course=[(manifest.parent/entry).resolve() for entry in entries]
        if len(set(course))!=len(course) or package_path not in course:
            raise ValueError('Course must contain the requested package exactly once')
        student_key=hashlib.sha256(args.student_id.encode()).hexdigest()
        state_dir=manifest.parent/'.lesson-state'/manifest.name/student_key
        lesson_index=course.index(package_path)
        path=state_dir/f'{lesson_index}.json'
    else:
        path=Path(args.state)
    if path.exists():
        options={"allow_resource_update": args.recover} if english else {}
        player=player_type.restore(package,json.loads(path.read_text()),session_id=args.session_id,
                                   student_id=args.student_id,**options)
        if args.recover:
            player.recover(capture_methods=args.capture_method, reviewer_ids=args.reviewer_id,
                           available_audio=args.available_audio, renderer_available=True if args.renderer_available else None)
    else:
        if args.recover:
            raise ValueError("No English session exists to recover")
        player=player_type(package,args.session_id,student_id=args.student_id,capture_methods=args.capture_method or [],renderer_available=args.renderer_available,include_optional=args.include_optional,**capabilities)
        if course and lesson_index:
            preceding = range(lesson_index-1, -1, -1)
            previous_index=next((i for i in preceding if (state_dir/f'{i}.json').is_file()),None)
            rule = package["source_cards"]["assessment"].get("prior_readiness_handoff", {}) if english else {}
            provider_id = rule.get("from_concept_id")
            if previous_index is not None:
                previous_path=state_dir/f'{previous_index}.json'
                previous_package=json.loads(course[previous_index].read_text())
                state=json.loads(previous_path.read_text())
                options={"allow_resource_update": True} if english else {}
                previous=player_type.restore(previous_package,state,session_id=state['core']['student_session_id'],
                                             student_id=args.student_id,**options)
                report=previous.verdict()
                bundles=[previous_package,*(revision.package for revision in previous.revisions)]
                needed=set()
                resource_sources = set()
                if english:
                    needed.update(target["source_card_id"] for target in report["next_revision_targets"])
                    resource_sources.update(target.get("source_concept_id") for target in report["next_revision_targets"]
                                            if target["reason"] in {"defer_access", "defer_review"})
                    resource_sources.discard(None)
                for item in report.get('revision_reports',[]):
                    if item.get('status') in PENDING_PREREQUISITE_FOLLOWUPS:
                        needed.add(item['source_card_id'])
                    elif item.get('status') in DEFERRED_REVISION_STATUSES or item.get('report_kind')=='final':
                        needed.add(item['assessment_card_id'])
                for earlier_path in reversed(course[:previous_index]):
                    needed.difference_update(item['source_cards']['assessment']['assessment_card_id'] for item in bundles)
                    resource_sources.difference_update(item.get("concept_id") for item in bundles)
                    if not needed and not provider_id and not resource_sources:
                        break
                    earlier=json.loads(earlier_path.read_text())
                    if (earlier['source_cards']['assessment']['assessment_card_id'] in needed
                            or earlier.get("concept_id") in resource_sources
                            or (provider_id and earlier.get("concept_id") == provider_id)):
                        bundles.append(earlier)
                player.add_prior_revision(report,student_id=args.student_id,revision_bundles=bundles)
            elif provider_id:
                for earlier_path in reversed(course[:lesson_index]):
                    earlier = json.loads(earlier_path.read_text())
                    if earlier.get("concept_id") == provider_id:
                        player.queue_prerequisite_checks(earlier)
                        break
    if args.readiness_package:
        provider = json.loads(Path(args.readiness_package).read_text())
        report = json.loads(Path(args.readiness_verdict).read_text())
        player.supply_prerequisite_evidence(report, provider)
    if args.resume:player.resume_after_pause()
    result=None
    if args.event:result=player.handle(json.loads(Path(args.event).read_text()))
    if args.receipt:result=player.acknowledge(**json.loads(Path(args.receipt).read_text()))
    turn=player.next_turn();player.save(path) # Persist the selected route before exposing it for playback.
    report=player.verdict()
    response = {'event_result': result, 'turn': turn,
                'verdict': report if turn is None or report['report_kind'] == 'final' else None}
    if args.review_request:
        response["review_request"] = player.review_request(args.review_request)
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0

def advance_science(args, package_path, package):
    from script_agent.science_runtime import ScienceLessonPlayer

    if any((args.review_request, args.reviewer_id, args.available_audio,
            args.readiness_package, args.readiness_verdict)):
        raise ValueError("The Science pilot uses visual selection and Kokoro narration")
    if args.course:
        manifest = Path(args.course).resolve()
        entries = json.loads(manifest.read_text())
        if not isinstance(entries, list) or not all(isinstance(name, str) and name for name in entries):
            raise ValueError("Course must be an ordered JSON array of package paths")
        course = [(manifest.parent / name).resolve() for name in entries]
        if len(course) != len(set(course)) or package_path not in course:
            raise ValueError("Course must contain the requested Science package exactly once")
        index = course.index(package_path)
        learner = hashlib.sha256(args.student_id.encode()).hexdigest()
        folder = manifest.parent / ".lesson-state" / manifest.name / learner
        path = folder / f"{index}.json"
    else:
        course, index = [], 0
        path = Path(args.state)
    if path.is_file():
        player = ScienceLessonPlayer.restore(package, json.loads(path.read_text()), session_id=args.session_id,
                                              student_id=args.student_id)
        if args.resume or args.recover:
            player.resume(renderer_available=True if args.renderer_available else None,
                          capture_methods=args.capture_method)
    else:
        if args.resume or args.recover:
            raise ValueError("No Science session exists to resume")
        player = ScienceLessonPlayer(package, args.session_id, student_id=args.student_id,
                                     capture_methods=args.capture_method or [], renderer_available=args.renderer_available)
        history = []
        for earlier_index, earlier_path in enumerate(course[:index]):
            earlier_state = folder / f"{earlier_index}.json"
            if not earlier_state.is_file():
                continue
            earlier = json.loads(earlier_path.read_text())
            snapshot = json.loads(earlier_state.read_text())
            previous = ScienceLessonPlayer.restore(earlier, snapshot, session_id=snapshot["session_id"],
                                                   student_id=args.student_id)
            history.append((previous.verdict(), earlier))
        player.attach_history(history)
    result = None
    if args.event:
        result = player.handle(json.loads(Path(args.event).read_text()))
    if args.receipt:
        result = player.acknowledge(**json.loads(Path(args.receipt).read_text()))
    turn = player.next_turn()
    player.save(path)
    report = player.verdict()
    print(json.dumps({"event_result": result, "turn": turn,
                      "verdict": report if turn is None or report["report_kind"] == "final" else None},
                     ensure_ascii=False, indent=2))
    return 0


if __name__=='__main__':raise SystemExit(main())
