"""Read-only event views. Keep repeated evidence outside the editable GEDCOM projection."""
from collections import Counter
import re

from . import dates, gedfile, project

PERSON_TAGS = {
    'BIRT': 'birth', 'CHR': 'christening', 'BAPM': 'baptism', 'DEAT': 'death',
    'BURI': 'burial', 'RESI': 'residence', 'OCCU': 'occupation', 'CENS': 'census',
    'EDUC': 'education', 'EMIG': 'emigration', 'IMMI': 'immigration', 'EVEN': 'event',
    'NATU': 'naturalization', 'FACT': 'fact', 'ADOP': 'adoption', 'CREM': 'cremation',
}
FAMILY_TAGS = {'MARR': 'marriage', 'DIV': 'divorce', 'ENGA': 'engagement', 'EVEN': 'event'}


def load(name):
    if not gedfile.is_ged(name):
        return project.load(name)
    return gedfile.load(project._site(name), include_events=True)


def ged_pages(node):
    pages = {}
    for ref in node.all('SOUR'):
        pointer = ref.value.strip()
        if pointer.startswith('@') and pointer.endswith('@'):
            for page in ref.all('PAGE'):
                text = gedfile._text(page).strip()
                if text:
                    pages.setdefault(pointer[1:-1], []).append(text)
    return pages


def ged_events(tree, node):
    """Keep PAGE on the assertion where it occurs, including repeated uses of one source."""
    tags = PERSON_TAGS if node.tag == 'INDI' else FAMILY_TAGS
    for part in node.children:
        if part.tag not in tags:
            continue
        value = tree._event(part)
        notes = [part.value] if part.value and part.value != 'Y' else []
        notes.extend(gedfile._text(n) for n in part.all('TYPE', 'NOTE'))
        if notes:
            value['note'] = ' · '.join(notes)
        value['pages'] = ged_pages(part)
        value['inline_sources'] = [gedfile._text(ref) for ref in part.all('SOUR')
                                   if ref.value and not ref.value.strip().startswith('@')]
        yield tags[part.tag], value


def entries(record, family=False):
    if '_read_events' in record:
        yield from record['_read_events']
        return
    keys = FAMILY_TAGS if family else PERSON_TAGS
    for key in dict.fromkeys(keys.values()):
        value = record.get(key)
        if isinstance(value, dict):
            yield key, value
        for other in record.get(key + '_alternatives') or []:
            if not isinstance(other, dict):
                raise ValueError(key + '_alternatives must contain event objects')
            yield key, dict(other, alternative=True)
    if not family:
        for item in record.get('residences') or []:
            if not isinstance(item, dict):
                raise ValueError('residences must contain event objects')
            yield item.get('place_event_kind') or 'residence', item


def refs(record, field='source_ids'):
    ids = record.get(field) or []
    if not isinstance(ids, list):
        raise ValueError(field + ' must be a list')
    return list(dict.fromkeys(str(sid) for sid in ids))


def _sort_date(item):
    # Sort by first recorded boundary, without inventing exact dates for ranges.
    date = str(item.get('date') or '').upper()
    match = re.search(r'\b(\d{3,4})\b(?:-(\d{2})(?:-(\d{2}))?)?', date)
    if not match:
        return (10000, 0, 0)
    year, month, day = match.groups()
    ged = re.search(r'(?:(\d{1,2}) )?([A-Z]{3}) $', date[:match.start()])
    if ged and ged[2] in dates.GED_MONTHS:
        month, day = dates.GED_MONTHS.index(ged[2]) + 1, ged[1]
    return int(year), int(month or 0), int(day or 0)


def query(data, *, person_id=None, source_id=None, offset=0, limit=50):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('expected offset >= 0 and limit 1–200')
    people = {p['id']: p for p in data.get('people', [])}
    sources = {s['id']: s for s in data.get('sources', [])}
    if person_id is not None and person_id not in people:
        raise ValueError('no such person: ' + person_id)
    if source_id is not None and not source_id.strip():
        raise ValueError('source_id required')
    rows = []
    for kind in ('people', 'families'):
        for record in data.get(kind, []):
            family = kind == 'families'
            ids = record.get('partners', []) if family else [record['id']]
            if person_id is not None and person_id not in ids:
                continue
            base = {'kind': kind, 'record_id': record['id'], 'person_ids': ids}
            if source_id is not None:
                for field in ('source_ids', 'identity_source_ids'):
                    if source_id in refs(record, field):
                        pages = record.get('_pages', {}).get(source_id, [])
                        rows.append(dict(base, field=field, scope='record', source_ids=[source_id],
                                         pages={source_id: pages} if pages else {},
                                         broken_source_ids=[] if source_id in sources else [source_id]))
            for index, (event, value) in enumerate(entries(record, family)):
                links = refs(value)
                if source_id is not None and source_id not in links:
                    continue
                rows.append(dict(base, scope='event', event=event, index=index,
                                 date=value.get('date'), place=value.get('place_as_recorded') or value.get('place'),
                                 note=str(value.get('note') or '')[:500], status=value.get('status'),
                                 alternative=bool(value.get('alternative')), source_ids=links,
                                 pages=value.get('pages', {}), inline_sources=value.get('inline_sources', []),
                                 broken_source_ids=[sid for sid in links if sid not in sources]))
    rows.sort(key=_sort_date)
    items = rows[offset:offset + limit]
    used = {sid for row in items for sid in row['source_ids']}
    if source_id is not None:
        used.add(source_id)
    return {'total': len(rows), 'counts': dict(Counter(row['scope'] for row in rows)),
            'items': items, 'next_offset': offset + limit if offset + limit < len(rows) else None,
            'people': {pid: people[pid].get('display_name', pid) for row in items
                       for pid in row['person_ids'] if pid in people},
            'sources': {sid: {k: sources[sid][k] for k in ('title', 'locator', 'url', 'hidden')
                              if k in sources[sid]} for sid in sorted(used) if sid in sources},
            'note': 'Explicit links only. Dates sort by first recorded year, undated entries last. '
                    'Repeated events can disagree. A citation does not verify a claim. Event notes limited to 500 characters.'}
