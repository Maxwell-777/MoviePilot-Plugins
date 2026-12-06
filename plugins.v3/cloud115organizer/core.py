"""115 cloud organizer core; independent of MoviePilot for offline testing."""
import re
import time
from pathlib import PurePosixPath

VIDEO = {'.mp4', '.mkv', '.avi', '.wmv', '.mov', '.m4v', '.ts'}
# Leading digits are source markers. The number after the letters is the catalog number.
CODE = re.compile(r'(?<![A-Z0-9])[0-9]*([A-Z]{2,10})([-_ ]?)(\d{2,5})(?!\d)', re.I)
FC2_CODE = re.compile(r'(?<![A-Z0-9])FC2[-_ ](?:PPV[-_ ]?)?(\d{5,10})(?!\d)', re.I)
SITE_PREFIX = re.compile(r'^(?:WWW\.)?[A-Z0-9-]+(?:\.[A-Z0-9-]+)+@', re.I)
# A trailing eight-digit checksum following a bracketed video resolution is
# common release metadata, and should not become a second compact code.
TRAILING_CRC = re.compile(r'(\[(?:480|720|1080|2160|4320)[PI]\][\s._-]*)(\[\d{2}[0-9A-F]{6}\])(?=\s*(?:\.(?:MP4|MKV|AVI|WMV|MOV|M4V|TS))?$)', re.I)
DISC = re.compile(r'(?<![A-Z0-9])(?:CD|DISC|DISK|PART|PT)[-_. ]*([1-9]\d?)(?!\d)', re.I)
# Keep explicit, common release variants; uncertain names are rejected.
VARIANT = re.compile(r'(?<![A-Z0-9])(?:UNCENSORED|LEAK|CHINESE|SUB|C)(?![A-Z0-9])|中文|字幕|無碼|无码|流出', re.I)
TEMP = re.compile(r'\.(?:part|partial|tmp|download|crdownload|aria2|!qB)$', re.I)

def identify(name):
    if TEMP.search(name): return None
    ext = PurePosixPath(name).suffix.lower()
    if ext not in VIDEO: return None
    stem = SITE_PREFIX.sub('', name[:-len(ext)].upper())
    no_crc = TRAILING_CRC.sub(lambda match: match.group(1) + ' ' * len(match.group(2)), stem)
    fc2 = list(FC2_CODE.finditer(no_crc))
    searchable = FC2_CODE.sub(lambda match: ' ' * len(match.group()), no_crc)
    matches = [match for match in CODE.finditer(searchable)
               if match.group(1) not in {'CD', 'DISC', 'DISK', 'PART', 'PT', 'FPS'}
               and not re.match(r'FPS(?![A-Z])', searchable[match.end():])
               # LTX-98T is a site/source tag, not a second LTX-98 code.
               and not (match.group(1).upper() == 'LTX' and match.group(3) == '98'
                        and re.match(r'T(?![A-Z0-9])', searchable[match.end():]))]
    # Japanese title prose can contain incidental tokens such as 2ND27 or BODY117.
    explicit_matches = [match for match in matches if match.group(2)]
    if len(explicit_matches) == 1 and not fc2:
        primary = explicit_matches[0]
        matches = [match for match in matches if match.group(2) or match.start() < primary.end()
                   or not re.search(r'[\u3040-\u30ff\u3400-\u9fff]', searchable[primary.end():match.start()])]
    tokens = {(match.group(1), match.group(2), match.group(3)) for match in matches}
    if fc2:
        if len({match.group(1) for match in fc2}) != 1 or tokens:
            return None
        tokens = {('FC2', '-', fc2[0].group(1))}
    codes = {(prefix, number) for prefix, _, number in tokens}
    if len(codes) == 1:
        prefix, number = next(iter(codes))
    else:
        # A separated code can disambiguate its zero-padded compact alias.
        explicit = {(prefix, number) for prefix, separator, number in tokens if separator}
        if len(explicit) != 1:
            return None
        prefix, number = next(iter(explicit))
        for other_prefix, separator, other_number in tokens:
            if (other_prefix, other_number) == (prefix, number):
                continue
            if other_prefix != prefix or separator or len(other_number) <= len(number) or int(other_number) != int(number):
                return None
    code = f'{prefix}-{number}'
    discs = set(DISC.findall(stem))
    if len(discs) > 1: return None
    suffix = '-CD' + next(iter(discs)) if discs else ''
    variants = set()
    for m in VARIANT.findall(stem):
        v = m.upper()
        variants.add('C' if v in {'C','CHINESE','SUB','中文','字幕'} else 'UNCENSORED' if v in {'UNCENSORED','無碼','无码'} else 'LEAK')
    if len(variants) > 1: return None
    if variants: suffix += '-' + next(iter(variants))
    for tag in ('4K', '8K', 'HDR', 'VR'):
        # Combined labels such as 4K60 still denote a 4K release.
        fps = r'(?:(?:24|30|50|60|120)(?:FPS)?)?' if tag in ('4K', '8K') else ''
        if re.search(r'(?<![A-Z0-9])' + tag + fps + r'(?![A-Z0-9])', stem): suffix += '-' + tag
    return code, code + suffix + ext


def available_name(name, occupied):
    if name.casefold() not in occupied:
        return name
    stem, extension = name.rsplit('.', 1)
    index = 1
    while f'{stem}-{index}.{extension}'.casefold() in occupied:
        index += 1
    return f'{stem}-{index}.{extension}'


class Organizer:
    def __init__(self, api, source, target, stable_seconds=600, max_items=20, now=None, clock=None):
        self.api, self.source, self.target = api, str(source), str(target)
        stable_seconds = int(stable_seconds)
        self.stable = 0 if stable_seconds == 0 else max(60, stable_seconds)
        self.maximum = max(1, min(int(max_items), 1000))
        self.now = time.time() if now is None else now
        # A fixed now keeps existing deterministic callers working. Production
        # samples actual time after each potentially slow directory listing.
        self.clock = clock if clock is not None else (time.time if now is None else lambda: self.now)
        if not self.source.isdigit() or not self.target.isdigit() or '0' in (self.source, self.target) or self.source == self.target:
            raise ValueError('源和目标必须是不同的非根目录 CID')

    def run(self, observations, write=False, *, report=None, only=None, only_names=None, settle=None,
            processed_folders=None, mark_folder=None):
        if report is None:
            report = []
        source = self.api.list(self.source)
        source_observed_at = self.clock()
        target = self.api.list(self.target)
        scoped = only is not None or only_names is not None
        # Scoped event/preview runs must preserve observations for other files,
        # including files inside source subfolders.
        obs = dict(observations) if scoped else {}
        candidates = []
        if settle is None:
            settle = lambda fid: None
        processed_folders = processed_folders or {}
        all_files = []
        source_names = {self.source: {str(item['id']): item['name'].casefold() for item in source}}
        for item in source:
            if not item['is_dir']:
                entry = dict(item, _source_cid=self.source, _display_name=item['name'],
                             _observed_at=source_observed_at)
                all_files.append(entry)
                continue
            folder_id = str(item['id'])
            folder_name = item['name']
            # Never traverse the archive root, or other folders in an event-scoped run.
            if folder_id == self.target or (only is not None and folder_id not in only):
                continue
            if folder_id in processed_folders:
                if only is not None:
                    settle(folder_id)
                continue
            contents = self.api.list(folder_id)
            observed_at = self.clock()
            source_names[folder_id] = {str(child['id']): child['name'].casefold() for child in contents}
            videos = [child for child in contents if not child['is_dir'] and not TEMP.search(child['name'])
                      and PurePosixPath(child['name']).suffix.lower() in VIDEO]
            if not videos:
                continue
            if any(not isinstance(child['size'], int) or child['size'] <= 0 for child in videos):
                report.append(f'跳过：{folder_name}（视频大小未知或为零，无法确定最大文件）')
                continue
            snapshot = sorted((str(child['id']), child['name'], child['size']) for child in videos)
            # Folder contents can arrive in stages, so all write modes wait
            # for two unchanged snapshots spanning at least one minute.
            if write:
                fingerprint = ['folder_videos', [list(item) for item in snapshot]]
                old = observations.get(folder_id, {})
                since = old.get('since', observed_at) if old.get('fingerprint') == fingerprint else observed_at
                obs[folder_id] = {'fingerprint': fingerprint, 'since': since}
                if observed_at - since < 60:
                    report.append(f'等待稳定：{folder_name}（子目录视频列表至少观察 60 秒）')
                    continue
            maximum = max(child['size'] for child in videos)
            largest = [child for child in videos if child['size'] == maximum]
            if len(largest) != 1:
                report.append(f'跳过：{folder_name}（最大视频大小相同，无法唯一选择）')
                continue
            child = largest[0]
            entry = dict(child, _source_cid=folder_id, _source_folder=folder_name,
                         _display_name=f"{folder_name}/{child['name']}", _folder_snapshot=snapshot,
                         _observed_at=observed_at)
            all_files.append(entry)
        if only_names is not None:
            present = {entry['_display_name'] for entry in all_files}
            present.update(entry['name'] for entry in all_files)
            for name in sorted(only_names - present):
                report.append(f'跳过：{name}（来源目录未找到指定文件）')
        # A failed or incomplete listing raises; never act on partial listings.
        for f in all_files:
            fid, name, size = str(f['id']), f['name'], f['size']
            folder_id = f.get('_source_cid') if f.get('_source_folder') else None
            display = f['_display_name']
            if (only is not None and (folder_id or fid) not in only) or (
                    only_names is not None and name not in only_names and display not in only_names):
                continue
            result = identify(name)
            if folder_id:
                ext = PurePosixPath(name).suffix.lower()
                folder_result = identify(f['_source_folder'] + ext)
                if result and folder_result and result[0] != folder_result[0]:
                    report.append(f"跳过：{display}（文件番号与来源文件夹番号不一致）")
                    continue
                # A filename with code-like text may be ambiguous, not merely
                # missing a code. Never let the folder mask that ambiguity.
                code_text = DISC.sub(' ', name)
                if not result and not (CODE.search(code_text) or FC2_CODE.search(code_text)):
                    # Parse both parts together so contradictory version/disc
                    # tags in the filename cannot be hidden by the fallback.
                    result = identify(f['_source_folder'] + ' ' + name)
            if not result:
                report.append(f"跳过：{display}（非视频、无法唯一识别或版本不明确）")
                if not folder_id:
                    settle(fid)
                continue
            if not isinstance(size, int) or size <= 0:
                report.append(f"跳过：{display}（大小未知或为零）")
                continue
            fingerprint = [name, size]
            old = observations.get(fid, {})
            observed_at = f['_observed_at']
            since = old.get('since', observed_at) if old.get('fingerprint') == fingerprint else observed_at
            obs[fid] = {'fingerprint': fingerprint, 'since': since}
            if self.stable and observed_at - since < self.stable:
                report.append(f"等待稳定：{display}")
                continue
            candidates.append((f, *result))
        folders = {}
        for item in target:
            folders.setdefault(item['name'].casefold(), []).append(item)
        reserved = {}
        # Only reuse folder listings in a read-only preview. Execution retains
        # fresh listings, including the checks immediately before each write.
        preview_contents = {}
        for f, code, out in candidates[:self.maximum]:
            name, fid = f['name'], str(f['id'])
            source_cid = f['_source_cid']
            folder_id = source_cid if f.get('_source_folder') else None
            display = f['_display_name']
            folder_key = code.casefold()
            matches = folders.get(folder_key, [])
            if len(matches) > 1 or (matches and not matches[0]['is_dir']):
                report.append(f"冲突跳过：{display}（目标目录名称不唯一或已被文件占用）")
                settle(folder_id or fid)
                continue
            destid = str(matches[0]['id']) if matches else None
            folder_name = matches[0]['name'] if matches else code
            if destid and not write:
                if destid not in preview_contents:
                    preview_contents[destid] = self.api.list(destid)
                contents = preview_contents[destid]
            else:
                contents = self.api.list(destid) if destid else []
            folder_reservations = reserved.setdefault(folder_key, set())
            occupied = {item['name'].casefold() for item in contents} | folder_reservations
            rename_first = name.casefold() in occupied
            if rename_first:
                # The old name cannot be moved safely. Choose a name safe in both folders.
                occupied |= {other_name for other_id, other_name in source_names[source_cid].items() if other_id != fid}
            out = available_name(out, occupied)
            folder_reservations.add(out.casefold())
            source_names[source_cid].pop(fid)
            path = f'{folder_name}/{out}'
            report.append(f"{'执行' if write else '预览'}：{display} → {path}")
            if write:
                if folder_id and mark_folder is None:
                    raise RuntimeError('缺少子目录处理记录，停止执行')
                # Do not mark on failed read-only validation. Persist immediately
                # before the first mkdir, rename or move can be attempted.
                def before_write():
                    if folder_id:
                        mark_folder(folder_id)
                    settle(folder_id or fid)
                destid = self._archive(f, code, destid, out, rename_first, before_write)
                folders[folder_key] = [{'id': destid, 'name': folder_name, 'is_dir': True}]
                report.append(f"完成：{path}")
            else:
                settle(folder_id or fid)
        return obs, report

    def _archive(self, file, code, destid, out, rename_first, before_write):
        # Revalidate the planned names before each write. Never retry an uncertain write.
        fid, name = str(file['id']), file['name']
        source_cid = file.get('_source_cid', self.source)
        if source_cid != self.source:
            parents = [item for item in self.api.list(self.source) if str(item['id']) == source_cid
                       and item['is_dir'] and item['name'] == file.get('_source_folder')]
            if len(parents) != 1 or source_cid == self.target:
                raise RuntimeError('来源子目录发生变化，停止执行')
        fresh_source = self.api.list(source_cid)
        if not any(str(item['id']) == fid and item['name'] == name and item['size'] == file['size']
                   and not item['is_dir'] for item in fresh_source):
            raise RuntimeError('源文件发生变化，停止本次执行')
        if source_cid != self.source:
            videos = [item for item in fresh_source if not item['is_dir'] and not TEMP.search(item['name'])
                      and PurePosixPath(item['name']).suffix.lower() in VIDEO]
            if (any(not isinstance(item['size'], int) or item['size'] <= 0 for item in videos)
                    or any(str(item['id']) != fid and item['size'] >= file['size'] for item in videos)
                    or sorted((str(item['id']), item['name'], item['size']) for item in videos)
                       != file['_folder_snapshot']):
                raise RuntimeError('来源子目录最大视频发生变化，停止执行')
        if rename_first and any(item['name'].casefold() == out.casefold() and str(item['id']) != fid
                                for item in fresh_source):
            raise RuntimeError('源目录出现同名条目，停止')

        matches = [item for item in self.api.list(self.target) if item['name'].casefold() == code.casefold()]
        started = False
        def begin():
            nonlocal started
            if not started:
                before_write()
                started = True
        if not destid:
            if matches:
                raise RuntimeError('目标目录在执行期间发生变化，停止')
            begin()
            destid = str(self.api.mkdir(self.target, code))
        elif len(matches) != 1 or str(matches[0]['id']) != destid or not matches[0]['is_dir']:
            raise RuntimeError('目标目录发生变化，停止')

        move_name = out if rename_first else name
        protected_names = {move_name.casefold(), out.casefold()}
        if any(item['name'].casefold() in protected_names for item in self.api.list(destid)):
            raise RuntimeError('目标出现同名条目，停止')
        if rename_first:
            begin()
            self.api.rename(fid, out)
            renamed = self.api.list(source_cid)
            if not any(str(item['id']) == fid and item['name'] == out for item in renamed):
                raise RuntimeError('无法确认源文件已改名，停止')
            if any(item['name'].casefold() == out.casefold() for item in self.api.list(destid)):
                raise RuntimeError('目标出现同名条目，停止')
        begin()
        self.api.move(fid, destid)
        if move_name != out:
            contents = self.api.list(destid)
            if not any(str(item['id']) == fid and item['name'] == move_name for item in contents):
                raise RuntimeError('无法确认文件已移动，停止')
            if any(item['name'].casefold() == out.casefold() and str(item['id']) != fid for item in contents):
                raise RuntimeError('目标出现同名条目，停止')
            self.api.rename(fid, out)
        return destid
