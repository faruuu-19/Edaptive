"""Deterministic Grade 1 assessment state, evaluator and verdict builder.

Promoted from the validated policy 1.1 reference; no artifact dependencies.

Call submit with captured slot values after asking slots separately. Missing slots
are returned as pending and consume no mathematical attempt. No LLM diagnosis.
"""
from collections import Counter
import copy
import hashlib
import json
import re

ONES='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS={'twenty':20,'thirty':30,'forty':40,'fifty':50,'sixty':60,'seventy':70,'eighty':80,'ninety':90}
STRUCTURED_METHODS={
    'written_addition':frozenset({'enter_column_record','speak_column_record'}),
    'counter_arrangement':frozenset({'move_counters','place_counters_by_keyboard'}),
    'chip_drawing':frozenset({'place_subtraction_chips','place_subtraction_chips_by_keyboard'}),
    'repeated_addition':frozenset({'enter_repeated_addition','dictate_repeated_addition'}),
    'array_layout':frozenset({'place_array_tiles','place_array_tiles_by_keyboard'}),
    'grid_trace':frozenset({'trace_grid_edges','trace_grid_edges_by_keyboard'}),
    'grid_pattern':frozenset({'paint_grid_cells','paint_grid_cells_by_keyboard'}),
    'category_sort':frozenset({'sort_category_items','sort_category_items_by_keyboard'}),
    'tally_table':frozenset({'write_tally_table','write_tally_table_by_keyboard'}),
    'graph_header':frozenset({'place_graph_labels','place_graph_labels_by_keyboard'}),
    'graph_marks':frozenset({'fill_graph_cells','fill_graph_cells_by_keyboard'}),
    'coin_counts':frozenset({'build_coin_amount','build_coin_amount_by_keyboard'}),
    'unit_spans':frozenset({'place_unit_spans','place_unit_spans_by_keyboard'}),
    'polygon_path':frozenset({'draw_polygon_path','draw_polygon_path_by_keyboard'}),
    'piece_cover':frozenset({'place_shape_pieces','place_shape_pieces_by_keyboard'}),
    'share_partition':frozenset({'divide_shape_shares','divide_shape_shares_by_keyboard'}),
    'clock_hands':frozenset({'set_clock_hands','set_clock_hands_by_keyboard'}),
}


def _integers(values,length,maximum):
    return isinstance(values,list) and len(values)==length and all(
        type(value)is int and 0<=value<=maximum for value in values)


def _written_addition(value):
    if not isinstance(value,dict) or set(value)!={'rows','carries','sum'}:
        raise ValueError('need two addend rows, carry marks and a sum row')
    rows=value['rows']
    if not isinstance(rows,list) or len(rows)!=2 or not all(_integers(row,3,9) for row in rows):
        raise ValueError('need three aligned digits in each addend row')
    if not _integers(value['carries'],2,1) or not _integers(value['sum'],3,9):
        raise ValueError('invalid carry marks or sum digits')
    return {**value,'rows':sorted(rows)}


def _count_record(value,length,moves=False):
    fields={'counts','moved'} if moves else {'counts'}
    if not isinstance(value,dict) or set(value)!=fields:
        raise ValueError('invalid construction record')
    counts=value['counts']
    if not isinstance(counts,list) or not 1<=len(counts)<=length or not _integers(counts,len(counts),100):
        raise ValueError('invalid collection counts')
    if moves and (type(value['moved'])is not int or not 0<=value['moved']<=100):
        raise ValueError('invalid move count')
    return value


def _counter_arrangement(payload,interaction):
    if not isinstance(payload,list) or not 1<=len(payload)<=len(interaction['counter_ids']):
        raise ValueError('invalid group arrangement')
    if not all(isinstance(group,list) and all(isinstance(item,str) for item in group) for group in payload):
        raise ValueError('invalid counter IDs')
    flat=[item for group in payload for item in group]
    if len(flat)!=len(set(flat)) or set(flat)!=set(interaction['counter_ids']):
        raise ValueError('use every supplied counter once')
    original=interaction.get('initial_groups')
    if original is None:
        return {'counts':sorted(len(group) for group in payload)}
    if len(payload)!=len(original):
        raise ValueError('the aligned groups cannot be removed')
    stayed=sum(len(set(before)&set(after)) for before,after in zip(original,payload))
    return {'counts':[len(group) for group in payload], 'moved':len(flat)-stayed}


def _chip_drawing(payload,interaction):
    if not isinstance(payload,list) or len(payload)!=3 or not all(
        isinstance(column,list) and all(type(chip)is int for chip in column) for column in payload):
        raise ValueError('need chips in the three columns')
    for column,capacity in zip(payload,interaction['chips_available_by_column']):
        if len(set(column))!=len(column) or any(not 1<=chip<=capacity for chip in column):
            raise ValueError('invalid chip placement')
    return {'counts':[len(column) for column in payload]}


def _equation_record(value):
    if not isinstance(value,dict) or set(value)!={'addends','total'}:
        raise ValueError('need addends and a total')
    addends=value['addends']
    if not isinstance(addends,list) or not 1<=len(addends)<=32 or not _integers(addends,len(addends),32):
        raise ValueError('invalid addends')
    if type(value['total'])is not int or not 0<=value['total']<=1024:
        raise ValueError('invalid total')
    return value


def _layout_record(value,split):
    fields={'grid','leftover','separators'} if split else {'grid','leftover'}
    if not isinstance(value,dict) or set(value)!=fields:
        raise ValueError('need the array and set-aside tiles')
    grid=value['grid']
    if not isinstance(grid,list) or not 1<=len(grid)<=32 or not isinstance(grid[0],list) or not 1<=len(grid[0])<=32:
        raise ValueError('invalid grid size')
    if not all(_integers(row,len(grid[0]),1) for row in grid):
        raise ValueError('array grid cannot have ragged rows')
    if type(value['leftover'])is not int or not 0<=value['leftover']<=32:
        raise ValueError('invalid set-aside count')
    if split:
        limits=len(grid) if split=='rows' else len(grid[0])
        separators=value['separators']
        if (not isinstance(separators,list) or len(separators)>=limits
                or not _integers(separators,len(separators),limits-1)
                or 0 in separators or len(set(separators))!=len(separators)):
            raise ValueError('invalid line placement')
        return {**value,'separators':sorted(separators)}
    return value


def _array_layout(payload,interaction):
    split=interaction.get('separator_axis')
    fields={'cells','set_aside','separators'} if split else {'cells','set_aside'}
    if not isinstance(payload,dict) or set(payload)!=fields or not isinstance(payload['cells'],list):
        raise ValueError('invalid array payload')
    cells=payload['cells']
    aside=payload['set_aside']
    if (not cells or not isinstance(aside,list) or not all(isinstance(row,list) for row in cells)
            or not all(isinstance(tile,str) for tile in aside)):
        raise ValueError('invalid array grid or tray')
    placed=[tile for row in cells for tile in row if tile is not None]
    used=placed+aside
    if not all(isinstance(tile,str) for tile in used) or len(used)!=len(set(used)) or set(used)!=set(interaction['tile_ids']):
        raise ValueError('each supplied tile must be placed or set aside once')
    value={'grid':[[int(tile is not None) for tile in row] for row in cells],'leftover':len(aside)}
    if 'fixed_grid' in interaction:
        height,width=interaction['fixed_grid']
        if len(cells)!=height or any(len(row)!=width for row in cells):
            raise ValueError('need the original grid dimensions')
    if split:value['separators']=payload['separators']
    return _layout_record(value,split)


def _grid_trace(value,interaction):
    limits=interaction['board_size']
    if not isinstance(value,list) or len(value)>256:
        raise ValueError('invalid set of traced edges')
    edges=[]
    for edge in value:
        if not _integers(edge,4,16) or any(n>limits[i%2] for i,n in enumerate(edge)):
            raise ValueError('edge endpoints are off the grid')
        start,end=edge[:2],edge[2:]
        dx,dy=abs(start[0]-end[0]),abs(start[1]-end[1])
        if max(dx,dy)!=1 or (dx+dy!=1 and not interaction.get('allow_diagonal')):
            raise ValueError('split drawn edges into unit segments')
        a,b=sorted((start,end))
        edges.append(tuple(a+b))
    return [list(edge) for edge in sorted(set(edges))]


def _grid_pattern(value,interaction):
    rows,columns=interaction['grid_size']
    labels=interaction['cell_symbols']
    if not isinstance(value,list) or len(value)!=rows or not all(
        isinstance(row,list) and len(row)==columns and all(item in labels for item in row)
        for row in value):
        raise ValueError('need one allowed mark per cell')
    return value


def _category_sort(value,interaction):
    categories=interaction['categories']
    if not isinstance(value,dict) or set(value)!=set(categories) or not all(
        isinstance(group,list) and all(isinstance(item,str) for item in group)
        for group in value.values()):
        raise ValueError('need one list for each named category')
    flat=[item for group in value.values() for item in group]
    if len(flat)!=len(set(flat)) or set(flat)!=set(interaction['item_ids']):
        raise ValueError('use each supplied object once')
    return {label:sorted(value[label]) for label in categories}


def _tally_table(value,interaction,capture=False):
    count=len(interaction['categories'])
    if not isinstance(value,dict) or set(value)!={'tallies','counts'} or not _integers(value['counts'],count,32):
        raise ValueError('need tally and written-number rows')
    tallies=value['tallies']
    if capture:
        if not isinstance(tallies,list) or len(tallies)!=count or not all(
            isinstance(row,list) and len(row)<=32 and all(flag is True for flag in row) for row in tallies):
            raise ValueError('need one entry per tally mark')
        tallies=[len(row) for row in tallies]
    if not _integers(tallies,count,32):
        raise ValueError('invalid tally rows')
    return {'tallies':tallies,'counts':value['counts']}


def _graph_header(value,interaction):
    if not isinstance(value,dict) or set(value)!={'title','labels'} or value['title'] not in interaction['titles']:
        raise ValueError('select a title from the supplied labels')
    labels=value['labels']
    if not isinstance(labels,list) or len(labels)!=len(interaction['categories']) or not all(
        label in interaction['categories'] for label in labels):
        raise ValueError('need a category label at each position')
    return value


def _graph_marks(value,interaction):
    if not isinstance(value,list) or len(value)!=len(interaction['categories']):
        raise ValueError('need an occupied-cell list for each category')
    height=interaction['axis_cells']
    for band in value:
        if (not isinstance(band,list) or len(band)>height or not _integers(band,len(band),height)
                or 0 in band or len(set(band))!=len(band)):
            raise ValueError('graph positions must identify distinct cells on the scale')
    return [sorted(band) for band in value]


def _coin_counts(value,interaction):
    if not _integers(value,len(interaction['denominations']),interaction['max_per_kind']):
        raise ValueError('need one non-negative count for each coin type')
    return value


def _unit_spans(value,interaction):
    if not isinstance(value,list) or len(value)>interaction['max_spans']:
        raise ValueError('invalid number of unit placements')
    limit=interaction['board_end']
    if not all(_integers(span,2,limit) and span[0]<span[1] for span in value):
        raise ValueError('each placement needs two increasing positions on the board')
    return sorted(value)


def _turn(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def _between(a,b,c):
    return all(min(x,z)<=y<=max(x,z) for x,y,z in zip(a,b,c))


def _segments_touch(a,b,c,d):
    turns=(_turn(a,b,c),_turn(a,b,d),_turn(c,d,a),_turn(c,d,b))
    if turns[0]*turns[1]<0 and turns[2]*turns[3]<0:
        return True
    return any(turn==0 and _between(x,y,z)
               for turn,(x,y,z) in zip(turns,((a,c,b),(a,d,b),(c,a,d),(c,b,d))))


def _polygon_record(value):
    fields={'sides','closed','simple','keeps_edges'}
    if (not isinstance(value,dict) or set(value)!=fields or type(value['sides'])is not int
            or not 1<=value['sides']<=12 or any(type(value[k])is not bool for k in fields-{'sides'})):
        raise ValueError('invalid polygon record')
    return value


def _polygon_path(payload,interaction):
    if not isinstance(payload,dict) or set(payload)!={'points','closed'} or type(payload['closed'])is not bool:
        raise ValueError('need points and a closed-path flag')
    points=payload['points']
    limit=interaction['board_limit']
    if not isinstance(points,list) or not 2<=len(points)<=13 or not all(_integers(p,2,limit) for p in points):
        raise ValueError('invalid polygon points')
    closed=payload['closed']
    points=points[:-1] if closed and len(points)>2 and points[0]==points[-1] else points.copy()
    repeat=len({tuple(p) for p in points})!=len(points)
    while len(points)>2:
        indices=range(len(points)) if closed else range(1,len(points)-1)
        straight=next((i for i in indices if _turn(points[i-1],points[i],points[(i+1)%len(points)])==0
                       and _between(points[i-1],points[i],points[(i+1)%len(points)])),None)
        if straight is None:
            break
        points.pop(straight)
    edges=list(zip(points,points[1:]+points[:1])) if closed else list(zip(points,points[1:]))
    indices=range(len(points)) if closed else range(1,len(points)-1)
    doubles_back=any(_turn(points[i-1],points[i],points[(i+1)%len(points)])==0 for i in indices)
    crossing=any(_segments_touch(a,b,c,d) for i,(a,b) in enumerate(edges) for j,(c,d) in enumerate(edges)
                 if j>i+1 and not (closed and i==0 and j==len(edges)-1))
    required=interaction['required_edges']
    kept=all(any((a==x and b==y) or (a==y and b==x)
                 for a,b in edges) for x,y in required)
    return _polygon_record({'sides':len(edges),'closed':closed,'simple':not (repeat or doubles_back or crossing),
                            'keeps_edges':kept})


def _piece_cover(value,interaction,capture=False):
    tiles=interaction['regions']
    limit=interaction['atom_count']
    maximum=interaction['piece_limit']
    if capture:
        if not isinstance(value,list) or len(value)>maximum or not all(isinstance(k,str) and k in tiles for k in value):
            raise ValueError('select the placement for each piece on the board')
        atoms=[cell for key in value for cell in tiles[key]]
        return {'covered':sorted(set(atoms)),'pieces':len(value),'overlap':len(atoms)!=len(set(atoms))}
    if (not isinstance(value,dict) or set(value)!={'covered','pieces','overlap'}
            or not isinstance(value['covered'],list) or not _integers(value['covered'],len(value['covered']),limit-1)
            or value['covered']!=sorted(set(value['covered'])) or type(value['overlap'])is not bool
            or type(value['pieces'])is not int or not 0<=value['pieces']<=maximum):
        raise ValueError('invalid piece coverage')
    return value


def _share_partition(value,interaction,capture=False):
    total=interaction['atom_count']
    if capture:
        if not isinstance(value,list) or len(value)>12 or not all(
            isinstance(group,list) and 1<=len(group)<=total and _integers(group,len(group),total-1) for group in value):
            raise ValueError('need a list of board places for each share')
        flat=[cell for group in value for cell in group]
        neighbors=interaction['adjacent_atoms']
        contiguous=True
        for group in value:
            pending=set(group)
            frontier=[pending.pop()]
            while frontier:
                reachable=pending.intersection(neighbors[frontier.pop()])
                pending.difference_update(reachable)
                frontier.extend(reachable)
            contiguous=contiguous and not pending
        return {'sizes':sorted(map(len,value)),'complete':len(set(flat))==total,
                'connected':contiguous,'overlap':len(set(flat))!=len(flat)}
    flags={'complete','connected','overlap'}
    if (not isinstance(value,dict) or set(value)!=flags|{'sizes'} or any(type(value[k])is not bool for k in flags)
            or not isinstance(value['sizes'],list) or len(value['sizes'])>12
            or not _integers(value['sizes'],len(value['sizes']),total)
            or 0 in value['sizes'] or value['sizes']!=sorted(value['sizes'])):
        raise ValueError('invalid share sizes')
    return value


def _clock_hands(value):
    if (not isinstance(value,dict) or set(value)!={'minute_tick','hour_tick'}
            or not _integers([value['minute_tick']],1,59) or not _integers([value['hour_tick']],1,719)):
        raise ValueError('need positions for both clock hands')
    return value


def _under_hundred(text):
    if text in ONES:
        return ONES.index(text)
    pieces=text.split()
    if pieces and pieces[0] in TENS:
        if len(pieces)==1:
            return TENS[pieces[0]]
        if len(pieces)==2 and pieces[1] in ONES[1:10]:
            return TENS[pieces[0]]+ONES.index(pieces[1])
    raise ValueError('ambiguous number')


def _under_thousand(text):
    hundred=re.fullmatch(r'(one|two|three|four|five|six|seven|eight|nine) hundred(?: (?:and )?(.+))?',text)
    if hundred:
        return ONES.index(hundred[1])*100+(_under_hundred(hundred[2])if hundred[2]else 0)
    return _under_hundred(text)


def number(value,*,metric_words=False):
    if type(value)is int:return value
    if not isinstance(value,str):raise ValueError('ambiguous number')
    if len(value)>512:raise ValueError('number response too long')
    text=value.lower().strip().replace('’',"'")
    text=re.sub(r'[.!?]$','',text)
    # Exact child-friendly wrappers only; conflicting/negated numbers still
    # require clarification. No model guesses what an utterance meant.
    text=re.sub(r'^(?:um|uh|erm)[, ]+','',text)
    text=re.sub(r"^(i think )?it's\s+",lambda m:(m[1]or'')+'it is ',text)
    text=re.sub(r'^(?:i think it is|i think|it is|there are|there is)\s+','',text)
    text=re.sub(r'\s+(?:altogether|in total|needed|please)$','',text)
    if re.fullmatch(r'-?\d+',text):return int(text)
    if metric_words and re.fullmatch(r'\d{1,3},\d{3}',text):return int(text.replace(',',''))
    text=re.sub(r'(?<=[a-z])-(?=[a-z])',' ',text)
    text=' '.join(text.split())
    # Counted objects are units. Hundred and thousand are numeric place words.
    match=re.fullmatch(r'(.+?)\s+(beads?|fingers?|cubes?|letters?|objects?|steps?|blocks?|sticks?|sides?|corners?|moves?)',text)
    if match:return number(match[1],metric_words=metric_words)
    if text=='one thousand':return 1000
    if metric_words:
        thousands=re.fullmatch(r'(one|two) thousand(?: (?:and )?(.+))?',text)
        if thousands:
            return ONES.index(thousands[1])*1000+(_under_thousand(thousands[2]) if thousands[2] else 0)
    return _under_thousand(text)


def normalize(value,kind):
    if kind=='number':return number(value)
    if kind in('number_sequence','unordered_number_pair'):
        if isinstance(value,str):
            # Sequences are captured as arrays by the input adapter. Only explicit
            # comma-separated speech transcripts are safe to parse here.
            pieces=re.split(r'\s*,\s*|\s+and\s+',value.strip(),flags=re.IGNORECASE)
            if len(pieces)==1:pieces=[value]
        elif isinstance(value,list):pieces=value
        else:raise ValueError('ambiguous sequence')
        nums=[number(v)for v in pieces]
        if kind=='unordered_number_pair':
            if len(nums)!=2:raise ValueError('two values required')
            nums.sort()
        return nums
    if kind=='choice':
        if not isinstance(value,str):raise ValueError('word response required')
        word=value.lower().strip(' .!?')
        word=re.sub(r'^(?:i choose|i pick)\s+','',word)
        word=re.sub(r'^the\s+','',word)
        return {'yes it does':'yes','no it does not':'no'}.get(word,word)
    if kind=='action_state':
        if not isinstance(value,dict):raise ValueError('widget state required')
        return value
    raise ValueError(kind)


def fingerprint(question):
    model=copy.deepcopy(question['stimulus'])
    for key in('instance_id','answers_hidden','assisted_display','colour_variant','layout_variant'):model.pop(key,None)
    # layout_variant drives actual transforms in the stimulus specification.
    return hashlib.sha256(json.dumps(model,sort_keys=True).encode()).hexdigest()


def normalize_slot(value,slot):
    kind=slot['response_type']
    if kind=='written_addition':return _written_addition(value)
    if kind=='repeated_addition':return _equation_record(value)
    if kind=='array_layout':return _layout_record(value,slot['interaction'].get('separator_axis'))
    if kind=='grid_trace':return _grid_trace(value,slot['interaction'])
    if kind=='grid_pattern':return _grid_pattern(value,slot['interaction'])
    if kind=='category_sort':return _category_sort(value,slot['interaction'])
    if kind=='tally_table':return _tally_table(value,slot['interaction'])
    if kind=='graph_header':return _graph_header(value,slot['interaction'])
    if kind=='graph_marks':return _graph_marks(value,slot['interaction'])
    if kind=='coin_counts':return _coin_counts(value,slot['interaction'])
    if kind=='unit_spans':return _unit_spans(value,slot['interaction'])
    if kind=='polygon_path':return _polygon_record(value)
    if kind=='piece_cover':return _piece_cover(value,slot['interaction'])
    if kind=='share_partition':return _share_partition(value,slot['interaction'])
    if kind=='clock_hands':return _clock_hands(value)
    if kind=='chip_drawing':
        record=_count_record(value,3)
        if len(record['counts'])!=3:raise ValueError('need all three place value columns')
        return record
    if kind=='counter_arrangement':
        original=slot['interaction'].get('initial_groups')
        record=_count_record(value,len(original) if original is not None else 32,original is not None)
        if original is not None and len(record['counts'])!=len(original):raise ValueError('need all original groups')
        return record
    if kind=='number' and isinstance(value,str) and slot.get('counted_unit_words'):
        # Only strip units when the exact slot asks for a count of that unit.
        words=sorted(slot['counted_unit_words'],key=len,reverse=True)
        units='|'.join(re.escape(word) for word in words)
        value=re.sub(r'\s+(?:'+units+r')(?=\s*(?:altogether|in total|needed|please)?[.!?]?\s*$)','',value,flags=re.I)
    if kind=='number' and isinstance(value,str) and len(value)<=64:
        unit=slot.get('currency_unit')
        pattern={'cents':r'^\s*(\d+)\s*¢\s*$', 'dollars':r'^\s*\$\s*(\d+)(?:\.00)?\s*$'}.get(unit)
        match=re.fullmatch(pattern,value) if pattern else None
        if match:return int(match[1])
    answer=number(value,metric_words=True) if slot.get('number_word_format')=='grade3_metric_integers' else normalize(value,kind)
    return slot.get('choice_aliases',{}).get(answer,answer) if kind=='choice' else answer


def classify(question,response):
    slots=question['delivery']['response_slots'];normalized={};good=[];bad=[];missing=[];unclear=[]
    for slot in slots:
        sid=slot['id']
        if sid not in response:missing.append(sid);continue
        try:value=normalize_slot(response[sid],slot)
        except ValueError:unclear.append(sid);continue
        if slot['response_type']=='choice':
            declared=[o['canonical_response']for o in slot.get('option_set',{}).get('options',[])]+slot['accepted_alternatives']
            if value not in declared:unclear.append(sid);continue
        if slot['response_type']=='action_state':
            # Resizing is an access/rendering contract violation, not evidence of a maths misconception.
            if value.get('lengths')!=slot['expected']['lengths']:return {'outcome':'access_failure','signatures':[],'normalized':normalized}
        normalized[sid]=value
        accepted=[slot['expected']]+slot['accepted_alternatives']
        (good if value in accepted else bad).append(sid)
    signatures=[]
    if bad:
        for signature in question['rubric']['misconception_signatures']:
            if all(normalized.get(k)==v for k,v in signature['slot_values'].items())and set(signature.get('require_correct_slots',[]))<=set(good):signatures.append(signature['misconception_id'])
    outcome='unclear'if unclear else'incomplete'if missing else'correct'if not bad else'partial'if good else'incorrect'
    return dict(outcome=outcome,correct_slots=good,incorrect_slots=bad,missing_slots=missing,unclear_slots=unclear,signatures=signatures,normalized=normalized)


class Session:
    def __init__(self,card,session_id='example-session',taught_steps=(),prior_fingerprints=(),available_response_types=None,renderer_ready=False,include_optional=False,available_capture_methods=None):
        self.allowed_skills=None
        self.card=card;self.session_id=session_id;self.questions={q['id']:q for q in card['questions']};self.skill_map={s['id']:s for s in card['skills']}
        self.taught=set(taught_steps);self.seen=set(prior_fingerprints);self.renderer_ready=renderer_ready;self.include_optional=include_optional
        self.types=set(['number','number_sequence','unordered_number_pair','choice','action_state',*STRUCTURED_METHODS]if available_response_types is None else available_response_types)
        self.capture_methods=set(available_capture_methods)if available_capture_methods is not None else {m for q in card['questions']for slot in q['delivery']['response_slots']for m in slot['interaction']['capture_methods']}
        self.states={s['id']:{'skill_id':s['id'],'state':'unknown','independent_correct_item_ids':[],'supported_correct_item_ids':[],'error_item_ids':[],'uncertain_item_ids':[],'evidence_item_ids':[],'revision_epoch':0,'current_epoch_correct':[],'signature_events':[]}for s in card['skills']}
        self.events=[];self.active=None;self.pending={};self.clarifications=0;self.presentations=0;self.per_skill=Counter();self.status='incomplete';self.reason='awaiting_teaching';self.elapsed_seconds=0;self.resolved=set();self.remediated=set()
        self.presentation_ready=False;self.quiet_offer_sent=False;self.choices_offered=False
        self.next_break_offer=card['adaptive_policy']['budgets']['break_offer_after_active_seconds']
        self.communication_events=[];self.interaction_evidence=[];self.submitted_event_ids=set();self.last_capture={}
        self.last_optional_offer_at=None

    def next(self):
        if self.status in('completed','paused','blocked_access')or self.reason in('budget_exhausted','unexpected_event','unexpected_route'):return None
        for binding in self.card['checkpoint_bindings']:
            if binding['after_concept_step_id']not in self.taught:continue
            for sid in binding['eligible_skill_ids']:
                skill=self.skill_map[sid]
                if self.allowed_skills is not None and sid not in self.allowed_skills:continue
                if sid in self.resolved or(not skill['required']and not self.include_optional):continue
                bad_prereqs=[p for p in skill['prerequisite_skill_ids']if self.states[p]['state']not in('consistent_independent_evidence','independent_after_revision')]
                if bad_prereqs and any(p not in self.resolved for p in bad_prereqs):continue
                if bad_prereqs:
                    self.states[sid]['state']='blocked_prerequisite';self.states[sid]['blocked_by_skill_ids']=bad_prereqs;self.resolved.add(sid);continue
                return self.enter(skill['entry_node'])
        required={s['id']for s in self.card['skills']if s['required']and(self.allowed_skills is None or s['id']in self.allowed_skills)}
        if required<=self.resolved:
            self.status='completed';self.reason='required_routes_resolved_with_gaps'if any(self.states[s]['state']not in('consistent_independent_evidence','independent_after_revision')for s in required)else'required_routes_resolved'
        else:self.reason='awaiting_teaching'
        self.active=None;return None

    def enter(self,qid):
        if self.status in('completed','paused','blocked_access')or self.reason in('budget_exhausted','unexpected_event','unexpected_route'):return None
        if qid not in self.questions:
            self.active=None;self.reason='unexpected_route';self.status='incomplete';return None
        q=self.questions[qid];sid=q['skill_id'];limits=self.card['adaptive_policy']['budgets']
        if not self._allows_item(q):return self.end_skill(sid,'inconclusive','revision_item_not_available')
        if self.presentations>=limits['max_question_presentations']:
            self.active=None;self.status='incomplete';self.reason='budget_exhausted';return None
        if self.per_skill[sid]>=limits['max_presentations_per_skill']:
            return self.end_skill(sid,'inconclusive','skill_budget_exhausted')
        if not self.renderer_ready or any(s['response_type']not in self.types or not set(s['interaction']['capture_methods'])&self.capture_methods for s in q['delivery']['response_slots']):
            self.active=None;self.status='blocked_access';self.reason='visual_or_response_mode_unavailable';return None
        if q['purpose']=='support':
            if sid in self.remediated:return self.end_skill(sid,'needs_revision'if self.states[sid]['error_item_ids']else'needs_more_evidence','support_already_used')
        elif fingerprint(q)in self.seen:
            # Freshness cannot change the instructional purpose of the requested node.
            candidates=[n for n in self.card['questions']if n['skill_id']==sid and n['purpose']==q['purpose']and fingerprint(n)not in self.seen and self._allows_item(n)]
            if not candidates:return self.end_skill(sid,'inconclusive','insufficient_fresh_items')
            q=candidates[0];qid=q['id']
        self.active=qid;self.pending={};self.clarifications=0;self.presentation_ready=False;self.quiet_offer_sent=False;self.choices_offered=False;self.last_capture={}
        self.reason='assessment_in_progress';return q

    def _allows_item(self,question):
        return not question.get('revision_reserve') or (
            self.allowed_skills is not None and question['skill_id'] in self.allowed_skills)

    def mark_ready(self,prompt_finished=True,visual_ready=True,demonstration_completed=False):
        if self.active is None or self.status in('paused','blocked_access','completed'):return None
        q=self.questions[self.active];sid=q['skill_id']
        if not prompt_finished or not visual_ready:return {'await_presentation':True}
        if q['purpose']=='support'and not demonstration_completed:return {'await_demonstration':True}
        if not self.presentation_ready:
            self.presentations+=1;self.per_skill[sid]+=1;self.seen.add(fingerprint(q))
            self.last_optional_offer_at=self.elapsed_seconds
            if q['purpose']=='support':self.remediated.add(sid);self.states[sid]['revision_epoch']+=1;self.states[sid]['current_epoch_correct']=[]
        self.presentation_ready=True;return {'wait_for_child':True}

    def submit(self,response):
        if self.active is None or self.status in('completed','paused','blocked_access')or self.reason=='budget_exhausted':return None
        if not self.presentation_ready:return {'await_presentation':True}
        q=self.questions[self.active];sid=q['skill_id'];state=self.states[sid]
        for slot in q['delivery']['response_slots']:
            key=slot['id']
            if key in self.pending and key in response:
                try:old=normalize_slot(self.pending[key],slot);new=normalize_slot(response[key],slot)
                except ValueError:continue
                if old in [slot['expected']]+slot['accepted_alternatives'] and old!=new:return self.event('unclear')
        self.pending.update(response);result=classify(q,self.pending)
        if result['outcome']=='access_failure':self.status='blocked_access';self.reason='invalid_widget_state';self.active=None;return None
        if result['outcome']=='incomplete':return {'await_slots':result['missing_slots']}
        if result['outcome']=='unclear':return self.event('unclear')
        correct=result['outcome']=='correct';assisted=q['purpose']=='support'
        record={'item_id':q['id'],'fingerprint':fingerprint(q),'skill_id':sid,'purpose':q['purpose'],'outcome':result['outcome'],'assisted':assisted,'language_scaffolded':any(e['question_id']==q['id']and e['event']=='language_help'for e in self.communication_events),'revision_epoch':state['revision_epoch'],'signatures':result['signatures'],'slot_result':result,'capture_methods':copy.deepcopy(self.last_capture),'measurement_scope':copy.deepcopy(q.get('measurement_contract',{}))}
        self.events.append(record);state['evidence_item_ids'].append(q['id'])
        state['state']='assessing'
        if correct:
            key='supported_correct_item_ids'if assisted else'independent_correct_item_ids';state[key].append(q['id'])
            if not assisted and q['purpose']!='diagnostic':state['current_epoch_correct'].append(q['id'])
        else:
            state['error_item_ids'].append(q['id'])
            if not assisted:state['signature_events']+=[{'misconception_id':m,'item_id':q['id'],'fingerprint':fingerprint(q),'purpose':q['purpose']}for m in result['signatures']]
        target=q['routes'][result['outcome']]
        if target.startswith('END_SKILL'):
            label={'END_SKILL_INDEPENDENT':'consistent_independent_evidence','END_SKILL_AFTER_REVISION':'independent_after_revision','END_SKILL_NEEDS_REVISION':'needs_revision'}[target]
            if label=='consistent_independent_evidence' and state['revision_epoch']:
                label='independent_after_revision'
            if label in('consistent_independent_evidence','independent_after_revision')and len(set(state['current_epoch_correct']))<2:
                # Diagnostic probes do not count as method mastery; require a second fresh success.
                unseen=[x for x in self.card['questions']if x['skill_id']==sid and x['purpose']in('verify','transfer','verify_after_support')and fingerprint(x)not in self.seen and self._allows_item(x)]
                return self.enter(unseen[0]['id'])if unseen else self.end_skill(sid,'inconclusive','insufficient_fresh_verification')
            return self.end_skill(sid,label,'skill_route_complete')
        return self.enter(target)

    def event(self,name):
        if self.active is None or self.status in('completed','paused','blocked_access')or self.reason=='budget_exhausted':return None
        q=self.questions[self.active];sid=q['skill_id']
        if name in('pause','stop'):
            self.status='paused';self.reason='child_requested_pause';return None
        if name in('input_failure','visual_failure'):
            self.status='blocked_access';self.reason=name;return None
        if not self.presentation_ready:return {'await_presentation':True}
        if name=='silence':
            if not any(e['question_id']==q['id']and e['event']=='silence_wait'for e in self.communication_events):self.communication_events.append({'question_id':q['id'],'event':'silence_wait','no_math_penalty':True})
            return {'wait_for_child':True,'mathematical_penalty':False}
        if name=='child_activity':self.quiet_offer_sent=False;self.last_optional_offer_at=self.elapsed_seconds;return {'wait_for_child':True}
        if name in('unclear','silence','off_topic'):
            if self.choices_offered:return {'wait_for_choice':True,'preserved_slots':list(self.pending)}
            self.clarifications+=1
            self.communication_events.append({'question_id':q['id'],'event':name,'no_math_penalty':True})
            if self.clarifications<=self.card['adaptive_policy']['child_waiting']['max_spoken_clarifications_before_choices']:return {'clarify':q['delivery'].get('clarification_by_input',{}).get('spoken'if any(m.startswith('spoken')for m in self.last_capture.values())else'other',q['feedback']['unclear']),'preserved_slots':list(self.pending)}
            self.choices_offered=True
            return {'offer_choices':self.card['adaptive_policy']['child_waiting']['choices'],'say':'We can try another way, take more time, or have a break.'}
        if name in('more_time','continue'):
            self.next_break_offer=self.elapsed_seconds+self.card['adaptive_policy']['budgets']['continue_deferral_seconds'];self.quiet_offer_sent=False;self.choices_offered=False;self.clarifications=0
            self.last_optional_offer_at=self.elapsed_seconds
            return {'wait_for_child':True}
        if name=='another_way':
            self.choices_offered=False;self.clarifications=0
            self.last_optional_offer_at=self.elapsed_seconds
            self.communication_events.append({'question_id':q['id'],'event':name,'no_math_penalty':True})
            return {'capture_methods':sorted({m for slot in q['delivery']['response_slots']for m in slot['interaction']['capture_methods']if m in self.capture_methods}),'preserved_slots':list(self.pending)}
        if name=='skip_for_now':
            self.communication_events.append({'question_id':q['id'],'event':name,'no_math_penalty':True});self.states[sid]['uncertain_item_ids'].append(q['id'])
            return self.end_skill(sid,'inconclusive','child_deferred_item')
        if name=='break':return self.event('pause')
        if name in('help','answer_requested'):
            self.events.append({'item_id':q['id'],'skill_id':sid,'purpose':q['purpose'],'outcome':name,'assisted':True,'revealed':name=='answer_requested'})
            if q['purpose']=='support':
                st=self.states[sid]
                return self.end_skill(sid,'needs_revision'if st['error_item_ids']else'supported_only'if st['supported_correct_item_ids']else'needs_more_evidence','further_support_requested')
            return self.enter(self.skill_map[sid]['nodes']['support'])
        self.status='incomplete';self.reason='unexpected_event';return None

    def tick(self,elapsed_seconds,idle_seconds=0,child_busy=False):
        if self.status in('paused','blocked_access','completed')or self.reason in('budget_exhausted','unexpected_event','unexpected_route'):return {'ignored':'session_not_accepting_input'}
        if elapsed_seconds<self.elapsed_seconds:raise ValueError('Elapsed time must be monotonic')
        self.elapsed_seconds=elapsed_seconds
        if not self.presentation_ready:return {'await_presentation':True}
        if child_busy:self.quiet_offer_sent=False;self.last_optional_offer_at=elapsed_seconds;return {'wait_for_child':True}
        if self.choices_offered:return {'wait_for_choice':True}
        if elapsed_seconds>=self.next_break_offer:
            self.choices_offered=True
            self.next_break_offer=elapsed_seconds+self.card['adaptive_policy']['budgets']['continue_deferral_seconds']
            return {'offer_choices':['more_time','break'],'say':'Would you like more time or a break?','mathematical_penalty':False}
        since_offer=elapsed_seconds-self.last_optional_offer_at if self.last_optional_offer_at is not None else elapsed_seconds
        if idle_seconds>=self.card['adaptive_policy']['child_waiting']['first_optional_offer_after_idle_seconds']and since_offer>=self.card['adaptive_policy']['child_waiting']['minimum_seconds_between_optional_offers']and not self.quiet_offer_sent:
            self.quiet_offer_sent=True
            self.choices_offered=True
            self.last_optional_offer_at=elapsed_seconds
            return {'offer_choices':self.card['adaptive_policy']['child_waiting']['choices'],'say':self.card['adaptive_policy']['child_waiting']['thinking_offer'],'mathematical_penalty':False}
        return {'wait_for_child':True}

    def submit_interaction(self,question_id,slot_id,capture_method,payload,event_id,submitted=False):
        if self.status in('paused','blocked_access','completed')or self.reason in('budget_exhausted','unexpected_event','unexpected_route'):return {'ignored':'session_not_accepting_input'}
        if event_id in self.submitted_event_ids:return {'ignored':'duplicate_event'}
        if question_id!=self.active:return {'ignored':'stale_question'}
        if not submitted:return {'draft_only':True}
        if not self.presentation_ready:return {'await_presentation':True}
        q=self.questions[self.active];slot=next((s for s in q['delivery']['response_slots']if s['id']==slot_id),None)
        if slot is None or capture_method not in self.capture_methods or capture_method not in slot['interaction']['capture_methods']:return {'input_issue':'unsupported_slot_or_capture'}
        if capture_method in('number_tiles','picture_or_word_choice'):
            option=next((o for o in slot['option_set']['options']if o['id']==payload),None)
            if option is None:return {'input_issue':'unknown_option'}
            value=option['canonical_response']
        elif capture_method=='select_two_groups':
            groups={g['id']:g['count']for g in q['stimulus'].get('selectable_groups',[])}
            if not isinstance(payload,list)or len(payload)!=2 or not all(isinstance(v,str)for v in payload)or len(set(payload))!=2 or not set(payload)<=set(groups):return {'input_issue':'select_two_distinct_groups'}
            value=sorted(groups[g]for g in payload)
        elif capture_method=='build_answer_quantity':
            if not isinstance(payload,dict)or not isinstance(payload.get('object_ids'),list)or not all(isinstance(v,str)for v in payload['object_ids'])or len(payload['object_ids'])!=len(set(payload['object_ids'])):return {'input_issue':'invalid_built_collection'}
            value=len(payload['object_ids'])
        elif capture_method in STRUCTURED_METHODS.get(slot['response_type'],()):
            try:
                if slot['response_type']=='counter_arrangement':value=_counter_arrangement(payload,slot['interaction'])
                elif slot['response_type']=='chip_drawing':value=_chip_drawing(payload,slot['interaction'])
                elif slot['response_type']=='array_layout':value=_array_layout(payload,slot['interaction'])
                elif slot['response_type']=='repeated_addition':value=_equation_record(payload)
                elif slot['response_type']=='tally_table':value=_tally_table(payload,slot['interaction'],capture=True)
                elif slot['response_type']=='polygon_path':value=_polygon_path(payload,slot['interaction'])
                elif slot['response_type']=='piece_cover':value=_piece_cover(payload,slot['interaction'],capture=True)
                elif slot['response_type']=='share_partition':value=_share_partition(payload,slot['interaction'],capture=True)
                else:value=normalize_slot(payload,slot)
            except ValueError:
                return {'input_issue':'invalid_construction'}
        else:value=payload
        self.submitted_event_ids.add(event_id);self.last_capture[slot_id]=capture_method
        self.interaction_evidence.append({'question_id':question_id,'slot_id':slot_id,'capture_method':capture_method,'event_id':event_id,'deliberately_submitted':True})
        return self.submit({slot_id:value})

    def end_skill(self,sid,label,reason):
        self.states[sid]['state']=label;self.states[sid]['terminal_reason']=reason;self.resolved.add(sid);self.active=None;return self.next()

    def verdict(self):
        report_states=copy.deepcopy(self.states)
        for state in report_states.values():
            if state['state']=='assessing':
                state['state']='independent_observed'if state['current_epoch_correct']else'supported_only'if state['supported_correct_item_ids']else'needs_more_evidence'
        followups=[]
        for sid,state in report_states.items():
            observed=[e for e in self.events if e.get('skill_id')==sid and not e.get('assisted')and e.get('outcome')=='correct'and e.get('purpose')!='diagnostic'and e.get('revision_epoch')==state['revision_epoch']]
            methods={m for e in observed for m in e.get('capture_methods',{}).values()}
            choice_only=bool(methods)and methods<={'number_tiles','picture_or_word_choice','spoken_or_typed_choice'}
            state['evidence_strength']='selection_only'if choice_only else'recorded_constructed_or_other_response'if methods else'response_format_unrecorded'
            state['language_scaffolded']=any(e.get('language_scaffolded')for e in observed)
            state['retention_status']='not_assessed'
            state['conceptual_generalization']='not_established_by_response_format_alone'
            if choice_only and state['state']in('consistent_independent_evidence','independent_after_revision'):
                followups.append({'skill_id':sid,'reason':'Correct selections are limited evidence; do not infer a misconception or mastery.','required_action':'fresh_constructed_or_concept_specific_transfer_check','status':'requires_fresh_authored_task_and_enabled_capture','source_card_id':self.card['assessment_card_id']})
            if state['state']=='blocked_prerequisite' and state.get('blocked_by_skill_ids'):
                followups.append({'skill_id':sid,'reason':'This skill was not assessed because prerequisite evidence was missing.',
                                  'required_action':'reassess_after_prerequisite_evidence','status':'waiting_for_prerequisite_evidence',
                                  'prerequisite_skill_ids':state['blocked_by_skill_ids'],'source_card_id':self.card['assessment_card_id']})
        misconceptions=[]
        for mis in self.card['misconceptions']:
            st=report_states[mis['skill_id']];ev=[e for e in st['signature_events']if e['misconception_id']==mis['id']]
            distinct={e['fingerprint']for e in ev};has_diagnostic=any(e['purpose']=='diagnostic'for e in ev)
            status='not_reproduced_after_revision'if ev and st['state']=='independent_after_revision'else'supported_in_this_assessment'if len(distinct)>=2 and has_diagnostic else'suspected'if ev else'inconclusive'if st['state']in('unknown','inconclusive','blocked_prerequisite','needs_more_evidence')else'not_observed'
            misconceptions.append({'misconception_id':mis['id'],'status':status,'supporting_item_ids':list(dict.fromkeys(e['item_id']for e in ev)),'contradicting_item_ids':st['independent_correct_item_ids'],'instructional_hypothesis':mis['hypothesis']if ev else None,'current_skill_state':st['state'],'interpretation':'Retain error history, but prioritize current skill evidence; later independent success may resolve the instructional need.'})
        scored=[e for e in self.events if not e['assisted']and e['outcome']in('correct','incorrect','partial')]
        n=sum(e['outcome']=='correct'for e in scored);den=len(scored)
        format_counts=Counter(m for e in scored for m in e.get('capture_methods',{}).values())
        required=[s for s in self.card['skills']if s['required']and(self.allowed_skills is None or s['id']in self.allowed_skills)]
        unassessed=[s['id']for s in required if self.states[s['id']]['state']in('unknown','blocked_prerequisite')]
        priorities={'needs_revision':0,'needs_more_evidence':1,'supported_only':1,'independent_observed':2,'inconclusive':2,'unknown':3,'independent_after_revision':4}
        candidates=sorted([s for s in required if report_states[s['id']]['state']in priorities],key=lambda s:priorities[report_states[s['id']]['state']])[:2]
        plans=[]
        for order,s in enumerate(candidates,1):
            st=report_states[s['id']];r=s['reteaching'];unknown=st['state']in('unknown','inconclusive','needs_more_evidence','independent_observed')
            plans.append({'skill_id':s['id'],'priority':order,'reason':'Establish missing evidence; do not assume a misconception.'if unknown else'Observed difficulty or assistance needs follow-up.'if st['state']in('needs_revision','supported_only')else'Independent success followed teaching; revisit later to check retention.',
              'action':'fresh_verification'if st['state']=='independent_observed'else'fresh_diagnostic_when_accessible'if unknown else'focused_revision'if st['state']in('needs_revision','supported_only')else'later_retrieval',
              'misconception_ids':[m['misconception_id']for m in misconceptions if m['misconception_id']in s['misconception_ids']and m['status']in('suspected','supported_in_this_assessment')],
              'concept_step_refs':r['concept_step_refs'],'teaching_refs':r['teaching_refs'],'visual_refs':r['visual_refs'],'child_facing_reteaching_lines':[]if unknown else r['child_facing_lines'],'fresh_recheck_required':True,'evidence_item_ids':st['evidence_item_ids']+st['uncertain_item_ids']})
        closing='We can take a break and come back.'if self.status=='paused'else'We will try again when the picture and controls work.'if self.status=='blocked_access'else'We can leave this here and come back.'if self.status=='incomplete'else'We have finished this practice. We will practise some parts again.'if plans else'You have finished these questions. We will revisit these ideas another day.'
        return copy.deepcopy({'schema_version':'grade1-assessment-verdict-1.1','student_session_id':self.session_id,'assessment_card_id':self.card['assessment_card_id'],'assessment_card_version':self.card['card_version'],'assessment_fingerprint':hashlib.sha256(json.dumps(self.card,sort_keys=True).encode()).hexdigest(),'concept_id':self.card['linked_concept']['concept_id'],'concept_version':self.card['linked_concept']['concept_version'],'status':self.status,'stop_reason':self.reason,
          'skills':[{k:v for k,v in s.items()if k not in('signature_events','current_epoch_correct')}for s in report_states.values()],
          'evidence_followups':followups,'misconceptions':misconceptions,'learning_score':{'independent_accuracy':round(100*n/den,1)if den else None,'numerator':n,'denominator':den,'capture_method_counts':dict(format_counts),'format_limitation':'Choice-only success may include guessing; prefer fresh constructed or action evidence when available. Canonical evaluator calls without recorded capture metadata do not establish a response format.','required_skill_coverage':{'with_usable_mathematical_evidence':sum(any(e.get('skill_id')==s['id']and e['outcome']in('correct','partial','incorrect')for e in self.events)for s in required),'total':len(required)},'meaning':'Session evidence only; not mastery probability.'},'unassessed_skill_ids':unassessed,'next_script_revision_plan':plans,
          'readiness_evidence':{'status':'external_readiness_not_assessed_by_this_card','requirements':copy.deepcopy(self.card.get('readiness_requirements',[]))},'measurement_limits':[{ 'question_id':q['id'],**q.get('measurement_contract',{})}for q in self.card['questions']],
          'interaction_evidence':copy.deepcopy(self.interaction_evidence),'communication_support_events':copy.deepcopy(self.communication_events),
          'resume_state':{'allowed_skills':sorted(self.allowed_skills)if self.allowed_skills is not None else None,'active_question_id':self.active,'pending_slots':copy.deepcopy(self.pending),'seen_fingerprints':sorted(self.seen),'presentations':self.presentations,'skill_states':copy.deepcopy(self.states),'events':copy.deepcopy(self.events),'taught_steps':sorted(self.taught),'per_skill_presentations':dict(self.per_skill),'remediated_skill_ids':sorted(self.remediated),'resolved_skill_ids':sorted(self.resolved),'clarifications':self.clarifications,'elapsed_seconds':self.elapsed_seconds,'presentation_ready':self.presentation_ready,'quiet_offer_sent':self.quiet_offer_sent,'choices_offered':self.choices_offered,'next_break_offer':self.next_break_offer,'last_optional_offer_at':self.last_optional_offer_at,'submitted_event_ids':sorted(self.submitted_event_ids),'last_capture':copy.deepcopy(self.last_capture),'available_response_types':sorted(self.types),'available_capture_methods':sorted(self.capture_methods),'renderer_ready':self.renderer_ready,'include_optional':self.include_optional},'child_facing_closing':closing})

    @classmethod
    def resume(cls,card,report):
        report=copy.deepcopy(report)
        if report['status']=='completed':raise ValueError('Completed assessment cannot be resumed')
        if report['assessment_card_id']!=card['assessment_card_id']or report['assessment_card_version']!=card['card_version']or report['concept_version']!=card['linked_concept']['concept_version']or report['assessment_fingerprint']!=hashlib.sha256(json.dumps(card,sort_keys=True).encode()).hexdigest():raise ValueError('Version or content mismatch')
        r=report['resume_state'];s=cls(card,report['student_session_id'],r['taught_steps'],r['seen_fingerprints'],available_response_types=r['available_response_types'],renderer_ready=r['renderer_ready'],include_optional=r['include_optional'],available_capture_methods=r['available_capture_methods'])
        s.allowed_skills=set(r['allowed_skills'])if r.get('allowed_skills')is not None else None
        s.active=r['active_question_id'];s.pending=r['pending_slots'];s.presentations=r['presentations'];s.states=r['skill_states'];s.events=r['events'];s.per_skill=Counter(r['per_skill_presentations']);s.remediated=set(r['remediated_skill_ids']);s.resolved=set(r['resolved_skill_ids']);s.clarifications=r['clarifications'];s.elapsed_seconds=r['elapsed_seconds'];s.reason='assessment_in_progress'
        for key in('presentation_ready','quiet_offer_sent','choices_offered','next_break_offer','last_capture','last_optional_offer_at'):setattr(s,key,r[key])
        s.submitted_event_ids=set(r['submitted_event_ids']);s.communication_events=report['communication_support_events'];s.interaction_evidence=report['interaction_evidence'];return s
