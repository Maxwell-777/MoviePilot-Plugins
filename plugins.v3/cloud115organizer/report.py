"""Summaries and detail rows for the most recent archive run."""

import re
from collections import Counter


STATUSES = {
    'archived': ('已归档', 'success'),
    'preview': ('预览', 'info'),
    'unconfirmed': ('未确认完成', 'error'),
    'conflict': ('重名冲突', 'warning'),
    'skipped': ('跳过', 'secondary'),
    'waiting': ('等待稳定', 'info'),
    'note': ('说明', 'secondary'),
}

PREFIXES = {
    '预览': 'preview', '执行': 'unconfirmed', '冲突跳过': 'conflict',
    '跳过': 'skipped', '等待稳定': 'waiting',
}

MAX_ROWS = 299


def make_report(lines, *, timestamp='', mode='', source='', target='', observation='', error=''):
    """Merge an attempted operation with its matching completion entry."""
    rows = []
    pending = {}
    for line in lines:
        label, separator, detail = line.partition('：')
        if label == '完成' and separator:
            row = pending.pop(detail, None)
            if row is None:
                rows.append({'status': 'archived', 'name': '', 'path': detail, 'reason': ''})
            else:
                row['status'] = 'archived'
            continue
        status = PREFIXES.get(label) if separator else None
        if not status:
            rows.append({'status': 'note', 'name': line, 'path': '', 'reason': ''})
            continue
        reason = ''
        if status in ('conflict', 'skipped') and detail.endswith('）') and '（' in detail:
            detail, _, reason = detail.rpartition('（')
            reason = reason[:-1]
        name, path = detail, ''
        if status in ('preview', 'unconfirmed', 'conflict') and ' → ' in detail:
            possible_name, _, possible_path = detail.rpartition(' → ')
            if re.fullmatch(r'[^/]+/[A-Z0-9-]+\.[a-z0-9]+', possible_path):
                name, path = possible_name, possible_path
        row = {'status': status, 'name': name, 'path': path, 'reason': reason}
        rows.append(row)
        if status == 'unconfirmed' and path:
            pending[path] = row

    priority = {status: index for index, status in enumerate(STATUSES)}
    rows.sort(key=lambda row: priority[row['status']])
    return {
        'timestamp': timestamp, 'mode': mode, 'source': source, 'target': target,
        'observation': observation, 'error': error,
        'counts': dict(Counter(row['status'] for row in rows)),
        'rows': rows[:MAX_ROWS], 'omitted': max(0, len(rows) - MAX_ROWS),
    }


def previous_report(value):
    if isinstance(value, dict) and 'rows' in value:
        return value
    if not isinstance(value, list) or not value:
        return None
    header = value[0].split(' · ')
    if len(header) >= 3 and header[1] in ('Dry Run', '写入'):
        observation = next((part for part in header[2:] if '稳定' in part), '')
        lines = [line for line in value[1:] if line != '本次没有可处理的文件。']
        result = make_report(lines, timestamp=header[0], mode=header[1], observation=observation)
        result['legacy_limit'] = len(value) >= MAX_ROWS + 1
        return result
    return make_report([], error='\n'.join(value))


def count_labels(report):
    primary = {'写入': 'archived', 'Dry Run': 'preview'}.get(report['mode'])
    return [
        (f'{label} {report["counts"].get(status, 0)}', color)
        for status, (label, color) in STATUSES.items()
        if status != 'note' and (status == primary or report['counts'].get(status))
    ]


def render_report(report):
    if not report:
        return [node('VAlert', '还没有运行报告。', type='info', variant='tonal')]

    counts = count_labels(report)
    summary = [node('VCardTitle', '最近一次整理', **{'class': 'text-subtitle-1 font-weight-bold'})]
    if report['mode']:
        preview = report['mode'] == 'Dry Run'
        mode_label = 'Dry Run · 只读预览' if preview else '归档执行'
        summary.append(node('div', content=[
            node('VChip', mode_label, color='info' if preview else 'primary', size='small', variant='tonal'),
            node('span', report['timestamp']),
            node('span', report['observation'], **{'class': 'text-medium-emphasis'}),
        ], **{'class': 'd-flex align-center flex-wrap ga-2 text-body-2 px-4 pb-2'}))
    if report['source'] and report['target']:
        summary.append(node('div', f'{report["source"]} → {report["target"]}',
                            **{'class': 'px-4 pb-2 text-body-2 font-weight-medium', 'style': {'overflow-wrap': 'anywhere'}}))
    if counts:
        summary.append(node('div', content=[
            node('VChip', title, color=color, variant='tonal') for title, color in counts
        ], **{'class': 'd-flex flex-wrap ga-2 px-4 pb-3'}))

    page = [node('VCard', content=summary, variant='outlined')]
    if report['error']:
        page.append(node('VAlert', report['error'], type='error', variant='tonal', density='compact'))

    if report['rows']:
        headings = node('thead', content=[node('tr', content=[
            node('th', '结果', scope='col', style={'width': '8rem'}),
            node('th', '原文件', scope='col'),
            node('th', '归档路径 / 说明', scope='col'),
        ])])
        wrap = {'overflow-wrap': 'anywhere', 'white-space': 'normal'}
        rows = []
        for item in report['rows']:
            label, color = STATUSES[item['status']]
            details = [node('div', item['path'], **{'class': 'font-weight-medium'})] if item['path'] else []
            reason = item['reason']
            if item['status'] == 'unconfirmed':
                reason = '本轮未确认操作完成，请检查源和目标目录。'
            if reason:
                details.append(node('div', reason, **{'class': 'text-medium-emphasis'}))
            rows.append(node('tr', content=[
                node('td', content=[node('VChip', label, color=color, size='small', variant='tonal')]),
                node('td', item['name'], style=wrap, **{'class': 'py-2'}),
                node('td', content=details, style=wrap, **{'class': 'py-2'}),
            ]))
        page.append(node('VTable', content=[headings, node('tbody', content=rows)],
                         density='compact', **{'class': 'text-body-2'}))
    elif not report['error']:
        page.append(node('div', '本次没有可处理的文件。', **{'class': 'text-body-2 text-medium-emphasis px-1'}))
    if report['omitted']:
        page.append(node('div', f'另有 {report["omitted"]} 条明细未展开，已计入上方统计。',
                         **{'class': 'text-caption text-medium-emphasis'}))
    if report.get('legacy_limit'):
        page.append(node('div', '旧版本报告可能只保留了最后一部分，统计按已有记录计算。',
                         **{'class': 'text-caption text-medium-emphasis'}))
    return [node('div', content=page, **{'class': 'd-flex flex-column ga-3'})]


def node(component, text='', content=None, **props):
    element = {'component': component, 'props': props}
    if text:
        element['text'] = text
    if content:
        element['content'] = content
    return element
