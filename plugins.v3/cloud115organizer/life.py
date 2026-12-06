"""Read the STRM helper's local event journal without starting a second 115 poller."""

import re
from hashlib import sha256
from pathlib import PurePosixPath

from .core import TEMP, VIDEO


HELPER_ID = 'P115StrmHelper'
POLL_SECONDS = 20
QUEUE_LIMIT = 1000
PAGE_SIZE = 1000
MAX_UNRESOLVED_ATTEMPTS = 45
WATERMARK_SQL = 'SELECT COALESCE(MAX(id), 0) FROM life_event'
# Only query journal records whose parent is the configured source, or a
# directory just confirmed to be its immediate child. These IDs come from a
# complete, validated source listing, never from event-provided paths.
def events_sql(child_cursors):
    values = []
    for value, cursor in child_cursors.items():
        value, cursor = str(value), str(cursor)
        if (not value.isascii() or not value.isdecimal() or int(value) <= 0
                or not cursor.isascii() or not cursor.isdecimal()):
            raise ValueError('invalid source child CID')
        values.append(f'({int(value)},{int(cursor)})')
    # A zero-row CTE supports an empty source without any unbound placeholders.
    children = 'VALUES ' + ','.join(values) if values else 'SELECT 0,0 WHERE 1=0'
    return f'''
        WITH child_cursor(cid, cursor) AS ({children})
        SELECT event.id, event.file_id, event.file_name, event.parent_id, event.file_category, event.type
        FROM life_event AS event
        LEFT JOIN child_cursor AS child ON (
          (event.parent_id = :source AND event.file_category = 0 AND event.file_id = child.cid)
          OR (event.file_category <> 0 AND event.parent_id = child.cid)
        )
        WHERE event.update_time >= :activated AND (
          (event.parent_id = :source AND event.file_category <> 0
            AND event.type IN (2, 6, 14, 23) AND event.id > :cursor)
          OR (child.cid IS NOT NULL AND event.id > child.cursor AND (
            (event.file_category = 0 AND event.type IN (6, 14, 17, 18, 23))
            OR (event.file_category <> 0 AND event.type IN (2, 6, 14, 23))
          ))
        ) ORDER BY event.id LIMIT :limit
    '''


def account_id(cookie):
    if not isinstance(cookie, str):
        return ''
    result = re.search(r'(?:^|;)\s*UID=([0-9]+)(?:_[^;]*)?(?:;|$)', cookie.strip())
    return result[1] if result else ''


def scope_key(c, account):
    # Keep only a fingerprint, never either cookie or the account identifier.
    material = '\0'.join(str(c.get(key) or '') for key in ('p115_instance', 'source_cid', 'target_cid'))
    return sha256(f'{account}\0{material}'.encode()).hexdigest()


def enqueue(state, rows, now, source, child_ids):
    source = str(source)
    children = {str(item) for item in child_ids}
    child_cursors = state.setdefault('child_cursors', {})
    for event_id, file_id, name, parent_id, category, _event_type in rows:
        parent_id, fid = str(parent_id), str(file_id)
        if int(category) == 0:
            # The directory must still be an immediate child at scan time.
            key = fid if parent_id == source and fid in children else None
            kind = 'folder'
        elif isinstance(name, str) and not TEMP.search(name) and PurePosixPath(name).suffix.lower() in VIDEO:
            key = fid if parent_id == source else parent_id if parent_id in children else None
            kind = 'file' if parent_id == source else 'folder'
        else:
            key = None
            kind = ''
        if key is not None and key not in state['pending']:
            if len(state['pending']) >= QUEUE_LIMIT:
                break
            state['pending'][key] = {'due': now, 'attempts': 0, 'kind': kind}
        if int(category) == 0 and parent_id == source and fid in children:
            child_cursors[fid] = max(int(child_cursors.get(fid, 0)), int(event_id))
        elif parent_id in children:
            child_cursors[parent_id] = max(int(child_cursors.get(parent_id, 0)), int(event_id))
        elif parent_id == source and int(category) != 0:
            state['cursor'] = max(int(state['cursor']), int(event_id))


def pending_ready(pending, now, limit):
    """Oldest due items get a turn; waiting in the queue never expires an item."""
    return sorted(
        (fid for fid, item in pending.items() if item['due'] <= now),
        key=lambda fid: (pending[fid]['due'], fid),
    )[:limit]


def defer_unsettled(pending, selected, observations, now, stable, retry_seconds):
    """Bound retries only for files that have actually been checked repeatedly."""
    expired = 0
    for fid in selected:
        if fid not in pending:
            continue
        item = pending[fid]
        item.pop('expires', None)  # Migrate records created by earlier versions.
        item['attempts'] = int(item.get('attempts', 0)) + 1
        if item['attempts'] >= MAX_UNRESOLVED_ATTEMPTS:
            pending.pop(fid)
            expired += 1
            continue
        observation = observations.get(fid, {})
        since = observation.get('since', now)
        fingerprint = observation.get('fingerprint') or []
        # Folder write scans observe their complete video snapshot for at least
        # 60 seconds even if individual file stability is configured as zero.
        wait = max(stable, 60) if fingerprint and fingerprint[0] == 'folder_videos' else stable
        item['due'] = max(now + retry_seconds, int(since + wait) + 1)
    return expired
