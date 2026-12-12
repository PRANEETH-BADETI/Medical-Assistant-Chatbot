"""Source-linked patient wording; ordering never invents a clinical urgency score."""
import re

from .answering import SelectionError


def condition_mentions(events):
    latest = {}
    for event in events:
        if event.get('category') != 'condition':
            continue
        key = re.sub(r'\s+', ' ', (event.get('label', '') + ' ' + event.get('value', '')).casefold()).strip()
        if key not in latest or (event.get('date') or '') > (latest[key].get('date') or ''):
            latest[key] = event
    ordered = sorted(latest.values(), key=lambda e: (e.get('date') or '', e.get('label', '')), reverse=True)
    return [{**event, 'id': i} for i, event in enumerate(ordered[:40], 1)]


def recorded_priority(events):
    """Only explicit urgency/advanced-stage wording; not a medical assessment."""
    rank = 0
    for event in events:
        if event.get('uncertain'):
            continue
        text = event.get('label', '') + ' ' + event.get('value', '')
        if re.search(r'\b(?:no|not|without)\b.{0,25}\b(?:urgent|critical|emergency|end.stage|stage 5)\b', text, re.I):
            continue
        if re.search(r'\b(?:urgent|critical|emergency)\b', text, re.I):
            rank = max(rank, 2)
        elif re.search(r'\b(?:end[ -]stage|stage (?:5|v))\b', text, re.I):
            rank = max(rank, 1)
    return rank, ('Urgency noted in report' if rank == 2 else 'Advanced stage recorded' if rank == 1 else 'Recorded history')


def readable_history(items, mentions):
    from .generation import UNSAFE_FORMAT, PERSONAL_CLAIM
    from .health_agent import number_keys, source_number_keys
    from types import SimpleNamespace
    import json
    lookup = {e['id']: e for e in mentions}
    seen = set()
    cards = []
    for item in items:
        ids = set(item.event_sources)
        if not ids or not ids <= lookup.keys() or ids & seen:
            raise SelectionError('Invalid history explanation references')
        evidence = [lookup[i] for i in dict.fromkeys(item.event_sources)]
        prose = item.title + ' ' + item.explanation
        allowed = source_number_keys([SimpleNamespace(
            text=json.dumps({k: e.get(k) for k in ('label', 'value', 'date')}), lab=None) for e in evidence])
        if number_keys(prose) - allowed or UNSAFE_FORMAT.search(prose) or PERSONAL_CLAIM.search(prose):
            raise SelectionError('Unsupported history explanation')
        original = ' '.join(e.get('label', '') + ' ' + e.get('value', '') for e in evidence).casefold()
        if any(word.casefold() not in original for word in re.findall(r'\b(?:mild|moderate|severe|urgent|critical|emergency)\b', prose, re.I)):
            raise SelectionError('Unrecorded severity in history explanation')
        rank, label = recorded_priority(evidence)
        cards.append({'title': item.title, 'explanation': item.explanation, 'events': evidence,
                      'date': max((e.get('date') or '' for e in evidence), default='') or None,
                      'priority': rank, 'priority_label': label, 'basis': 'generated'})
        seen.update(ids)
    # Preserve uncovered recorded conditions rather than silently omitting them.
    for identifier, event in lookup.items():
        if identifier in seen:
            continue
        rank, label = recorded_priority([event])
        cards.append({'title': event['label'], 'explanation': None, 'events': [event],
                      'date': event.get('date'), 'priority': rank, 'priority_label': label,
                      'basis': 'source_wording'})
    return sorted(cards, key=lambda c: (c['priority'], c['date'] or ''), reverse=True)
