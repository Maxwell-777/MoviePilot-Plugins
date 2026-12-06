from datetime import datetime
from threading import Lock
from time import time
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from app.sdk.plugin import _PluginBase
from app.sdk import scheduler as scheduler_sdk
from app.sdk.logging import logger
from .core import Organizer
from .life import HELPER_ID, POLL_SECONDS, PAGE_SIZE, WATERMARK_SQL, account_id, enqueue, scope_key
from .report import count_labels, make_report, node, previous_report, render_report

class Cloud115Organizer(_PluginBase):
    plugin_name = '115 云端自动整理'
    plugin_desc = '通过 115 API 预览、重命名和归档视频'
    plugin_icon = 'https://raw.githubusercontent.com/jxxghp/MoviePilot-Frontend/refs/heads/v2/src/assets/images/misc/u115.png'
    plugin_version = '0.1.13'
    plugin_author = 'Community'
    author_url = 'https://github.com/jxxghp/MoviePilot'
    plugin_config_prefix = 'cloud115organizer_'
    plugin_order = 99
    auth_level = 1
    _lock = Lock()

    def init_plugin(self, config=None):
        self.config = dict(config or {})
        self._life_status = '正在连接 STRM 助手的生活事件记录。'
        if not self.config.get('life_events') and self.get_data('life_queue'):
            self.del_data('life_queue')
        action = self.config.get('once')
        if action and action != 'none':
            names = str(self.config.get('preview_files') or '').splitlines() if action == 'preview' else []
            names = [name.strip() for name in names if name.strip()]
            self.config['once'] = 'none'
            self.config['preview_files'] = ''
            self.update_config(self.config)
            ok = scheduler_sdk.add_plugin_once_job(self.__class__.__name__, 'manual', self.run_manual,
                                                    '115 整理手动运行', delay_seconds=3,
                                                    func_kwargs={'action': action, 'names': names})
            if not ok: logger.warning('115 整理手动任务未能加入调度器')

    def get_state(self): return bool(getattr(self, 'config', {}).get('enabled'))
    @staticmethod
    def get_command(): return []
    def get_api(self): return []
    def get_service(self):
        c = getattr(self, 'config', {})
        if not c.get('enabled'):
            return []
        services = []
        if c.get('cron'):
            try:
                trigger = CronTrigger.from_crontab(str(c['cron']))
            except ValueError:
                logger.error('115 整理：Cron 表达式无效')
            else:
                services.append({'id': 'Cloud115Organizer.Scan', 'name': '115 云端整理',
                                 'trigger': trigger, 'func': self.run_scheduled, 'kwargs': {}})
        if c.get('life_events'):
            services.append({'id': 'Cloud115Organizer.Life', 'name': '115 生活事件联动',
                             'trigger': IntervalTrigger(seconds=POLL_SECONDS),
                             'func': self.run_life, 'kwargs': {}})
        return services

    def run_scheduled(self): self._run(False)
    def run_manual(self, action='preview', names=None):
        self._run(action == 'execute', manual=True, only_names=set(names) if action == 'preview' and names else None)

    def run_life(self):
        if not self.get_state() or not self.config.get('life_events') or not self._lock.acquire(blocking=False):
            return
        try:
            self._consume_life_events()
        except Exception:
            message = '无法读取 STRM 助手的生活事件记录，将在下一轮重试。'
            if self._life_status != message:
                logger.warning(message)
            self._life_status = message
        finally:
            self._lock.release()

    def _consume_life_events(self):
        from sqlalchemy import text
        from .adapter import Api115
        from .life import defer_unsettled, events_sql, pending_ready
        from time import sleep

        c = self.config
        helper = self.get_config(HELPER_ID) or {}
        if not (helper.get('enabled') and helper.get('monitor_life_enabled')
                and helper.get('monitor_life_paths') and helper.get('monitor_life_event_modes')):
            self._life_status = '等待 STRM 助手开启「监控 115 生活事件」并设置目录和事件。'
            return
        disk = self.get_config(str(c.get('p115_instance') or 'P115Disk')) or {}
        cookie = disk.get('cookie')
        uid = account_id(cookie)
        if not uid or uid != account_id(helper.get('cookies')):
            self._life_status = '无法确认 STRM 助手与 P115Disk 使用同一个 115 账号，联动暂停。'
            return
        key = scope_key(c, uid)
        state = self.get_data('life_queue') or {}
        database = self.get_database(HELPER_ID)
        now = int(time())
        if state.get('scope') != key:
            api = Api115(cookie, c.get('delay_seconds') or 2)
            source = api.directory_id(c.get('source_cid'))
            target = api.directory_id(c.get('target_cid'))
            if source == target:
                self._life_status = '来源和归档目录相同，生活事件联动暂停。'
                return
            with database.session() as session:
                cursor = int(session.execute(text(WATERMARK_SQL)).scalar_one())
            self.save_data('life_queue', {'scope': key, 'source': source, 'target': target, 'cursor': cursor,
                                          'activated': int(time()), 'pending': {}})
            self._life_status = '已连接 STRM 助手，等待来源目录出现新增视频。'
            logger.info('115 生活事件联动就绪，开始接收新事件。')
            return

        pending = state['pending']
        before = (state['cursor'], len(pending), dict(state.get('child_cursors') or {}))
        stable = int(c.get('stable_seconds') if c.get('stable_seconds') not in (None, '') else 600)
        # Validate scope against the current, completely paginated source list.
        # This is one targeted directory read, not an account-wide drive scan.
        source_listing = Api115(cookie, c.get('delay_seconds') or 2).list(state['source'])
        child_ids = {str(item['id']) for item in source_listing
                     if item['is_dir'] and str(item['id']) != str(state['target'])}
        with database.session() as session:
            rows = session.execute(text(events_sql({cid: (state.get('child_cursors') or {}).get(cid, 0)
                                                      for cid in child_ids})), {
                'cursor': state['cursor'], 'source': int(state['source']),
                'activated': state['activated'], 'limit': PAGE_SIZE,
            }).all()
        enqueue(state, rows, now, state['source'], child_ids)
        selected = pending_ready(pending, now, max(1, min(int(c.get('max_items') or 20), 1000)))
        if before != (state['cursor'], len(pending), state.get('child_cursors') or {}):
            self.save_data('life_queue', state)
        if selected:
            # _run_locked creates its own API client with a fresh rate limiter.
            # Keep at least three seconds between the scope read and that client.
            sleep(max(3.0, float(c.get('delay_seconds') or 2)))
            def settle(fid):
                pending.pop(fid, None)
                self.save_data('life_queue', state)

            with_scope = (state['source'], state['target'])
            observations = self._run_locked(only=set(selected), settle=settle, expected_scope=with_scope)
            if observations is False:
                self.del_data('life_queue')
                self._life_status = '目录已变化，下一轮将为新目录重新建立事件起点。'
                return
            if observations is None:
                for fid in selected:
                    if fid in pending:
                        pending[fid]['due'] = int(time()) + POLL_SECONDS
                self.save_data('life_queue', state)
                self._life_status = '生活事件处理失败，剩余文件将在下一轮重试。'
                return
            remaining = any(fid in pending for fid in selected)
            expired = defer_unsettled(pending, selected, observations, int(time()), stable, POLL_SECONDS)
            if expired:
                logger.warning('115 生活事件中 %s 个文件多次未就绪，已移出事件队列，请手动检查来源目录。', expired)
            if remaining:
                self.save_data('life_queue', state)
        self._life_status = '已连接 STRM 助手，等待来源目录出现新增视频。'
        if pending:
            self._life_status = f'已连接 STRM 助手，有 {len(pending)} 个事件文件等待处理。'

    def _run(self, requested_write=False, manual=False, *, only_names=None):
        if not self.get_state(): return
        if not self._lock.acquire(blocking=False):
            logger.warning('115 整理：已有任务运行，本次跳过')
            return
        try:
            self._run_locked(requested_write, manual, only_names=only_names)
        finally:
            self._lock.release()

    def _run_locked(self, requested_write=False, manual=False, *, only=None, only_names=None,
                    settle=None, expected_scope=None):
        c = self.config
        # A manual preview stays read-only regardless of the write switches.
        write = bool(only_names is None and not c.get('dry_run', True) and c.get('enable_write', False)
                     and (requested_write or not manual))
        mode = '写入' if write else 'Dry Run'
        source_label = str(c.get('source_cid') or '').strip()
        target_label = str(c.get('target_cid') or '').strip()
        observation = '生活事件触发' if only is not None else ''
        if only_names is not None:
            observation = '指定文件预览'
        report = []
        error = ''
        try:
            config = self.get_config(str(c.get('p115_instance') or 'P115Disk')) or {}
            cookie = config.get('cookie') if isinstance(config, dict) else None
            if not isinstance(cookie, str) or not cookie.strip():
                error = '未找到 P115Disk 的登录信息，请检查插件实例 ID 与登录状态。'
                return
            from .adapter import Api115
            api = Api115(cookie, c.get('delay_seconds') or 2)
            source = api.directory_id(source_label)
            target = api.directory_id(target_label)
            if expected_scope and expected_scope != (source, target):
                error = '来源或归档目录 ID 已变化，本批生活事件已停止。'
                return False
            stable_seconds = c.get('stable_seconds')
            if stable_seconds is None or stable_seconds == '':
                stable_seconds = 600
            worker = Organizer(api, source, target,
                               stable_seconds, c.get('max_items') or 20)
            timing = '免稳定等待' if worker.stable == 0 else f'稳定观察 {worker.stable} 秒'
            observation = f'{observation} · {timing}' if observation else timing
            uid = account_id(cookie)
            # Folder IDs are account-wide; do not lose protection when paths or instances change.
            folder_scope = scope_key({}, uid)
            history = self.get_data('processed_folders')
            if history is None:
                history = {}
            if not isinstance(history, dict) or not isinstance(history.get(folder_scope, {}), dict):
                raise RuntimeError('子目录处理记录格式错误')
            processed_folders = history.get(folder_scope, {})

            def mark_folder(folder_id):
                # Persist before any uncertain write: never treat a remaining advert as a new main video.
                if not uid:
                    raise RuntimeError('无法确认账号，不能安全记录已处理子目录')
                updated = dict(history)
                marked = dict(processed_folders)
                marked[str(folder_id)] = int(time())
                updated[folder_scope] = marked
                self.save_data('processed_folders', updated)
                history.clear()
                history.update(updated)
                processed_folders.update(marked)

            obs, _ = worker.run(self.get_data('observations') or {}, write=write,
                                report=report, only=only, only_names=only_names, settle=settle,
                                processed_folders=processed_folders, mark_folder=mark_folder)
            self.save_data('observations', obs)
            if write and only is None and any(line.startswith('等待稳定：') for line in report):
                ok = scheduler_sdk.add_plugin_once_job(
                    self.__class__.__name__, 'folder_retry', self.run_scheduled,
                    '115 文件稳定后复查', delay_seconds=65)
                if not ok:
                    logger.warning('115 整理：子目录复查任务未能加入调度器，等待下一次扫描')
            return obs
        except ImportError:
            error = '当前环境无法导入 115 客户端，请检查 MoviePilot 的 115 依赖。'
        except Exception:
            # Exception strings can contain HTTP headers or credentials. Do not log them.
            error = '运行中断。请检查 115 登录、目录和网络。'
            if write and report:
                error += ' 请核对已归档或未确认完成的文件，再重新运行。'
        finally:
            result = make_report(
                report, timestamp=datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z'),
                mode=mode, source=source_label, target=target_label, observation=observation, error=error,
            )
            self.save_data('report', result)
            counts = '，'.join(label for label, _ in count_labels(result))
            if error:
                logger.error('115 整理未完成（%s）：%s。%s', mode, counts, error)
            else:
                logger.info('115 整理完成（%s）：%s', mode, counts)

    def get_form(self):
        def field(model, label, hint, **props):
            return {
                'component': 'VTextField',
                'props': {
                    'model': model, 'label': label, 'hint': hint, 'persistent-hint': True,
                    'variant': 'outlined', 'density': 'compact', **props,
                },
            }

        def switch(model, label):
            return {
                'component': 'VSwitch',
                'props': {'model': model, 'label': label, 'density': 'compact', 'hide-details': True},
            }

        def section(title, columns):
            return {
                'component': 'VCard',
                'props': {'variant': 'outlined'},
                'content': [
                    {
                        'component': 'VCardTitle',
                        'props': {'class': 'text-subtitle-1 font-weight-bold px-4 pt-3 pb-1'},
                        'text': title,
                    },
                    {
                        'component': 'VCardText',
                        'props': {'class': 'px-4 pt-1 pb-3'},
                        'content': [{
                            'component': 'VRow',
                            'props': {'dense': True},
                            'content': [
                                {'component': 'VCol', 'props': {'cols': 12, 'md': width}, 'content': [item]}
                                for width, item in columns
                            ],
                        }],
                    },
                ],
            }

        manual = {
            'component': 'VSelect',
            'props': {
                'model': 'once', 'label': '保存后手动运行一次',
                'hint': '选「预览」后保存，约 3 秒后启动一轮只读扫描。',
                'persistent-hint': True, 'variant': 'outlined', 'density': 'compact',
                'items': [
                    {'title': '不运行', 'value': 'none'},
                    {'title': '预览', 'value': 'preview'},
                    {'title': '执行归档（需要写入许可）', 'value': 'execute'},
                ],
            },
        }
        protection_hint = {
            'component': 'VAlert',
            'props': {
                'type': 'info', 'variant': 'tonal', 'density': 'compact',
                'text': '关闭 Dry Run 并打开写入许可后，手动执行和定时扫描才会修改网盘。',
            },
        }
        form = {
            'component': 'VForm',
            'props': {'class': 'd-flex flex-column ga-3'},
            'content': [
                section('115 登录与目录', [
                    (6, field('source_cid', '来源目录', '扫描直属视频及一级子目录；子目录仅选最大的直属视频。',
                              placeholder='例如 云下载/1')),
                    (6, field('target_cid', '归档目录', '按番号建立目录。文件同名时，在扩展名前加 -1、-2 等。',
                              placeholder='例如 云下载/2')),
                    (12, field('p115_instance', '115 登录来源（插件实例 ID）',
                               '复用 MoviePilot 内已保存的登录。单实例保留 P115Disk。')),
                ]),
                section('扫描节奏', [
                    (5, switch('life_events', '监听 STRM 助手的生活事件')),
                    (7, {'component': 'div', 'text': '收到来源目录的新增视频事件后自动整理。每 20 秒查一次助手的本地记录。',
                         'props': {'class': 'text-body-2 text-medium-emphasis pt-2'}}),
                    (12, field('cron', '定时扫描（Cron）',
                               '留空只手动运行。*/10 * * * * 每 10 分钟扫描，0 3 * * * 每天 03:00（容器时区）。',
                               placeholder='留空关闭定时')),
                    (4, field('stable_seconds', '文件稳定观察',
                              '填 0 时直属文件可立即处理；子目录写入固定至少观察 60 秒。稳定不代表下载完成。',
                              type='number', min=0, suffix='秒')),
                    (4, field('delay_seconds', '115 请求间隔',
                              '一次请求结束后至少等多久再发下一次。推荐从 2 秒开始。',
                              type='number', min=2, suffix='秒')),
                    (4, field('max_items', '单轮候选上限',
                              '每轮最多检查多少个已稳定的候选文件。支持 1–1000，默认 20。',
                              type='number', min=1, max=1000, suffix='个')),
                ]),
                section('运行与写入保护', [
                    (4, switch('enabled', '启用插件')),
                    (4, switch('dry_run', 'Dry Run（只预览）')),
                    (4, switch('enable_write', '允许云端写入')),
                    (12, manual),
                    (12, {'component': 'VTextarea', 'props': {
                        'model': 'preview_files', 'label': '仅预览这些文件（可选）',
                        'hint': '手动选「预览」时生效，每行填写一个完整文件名。留空预览整个来源目录。',
                        'persistent-hint': True, 'variant': 'outlined', 'density': 'compact', 'rows': 2,
                    }}),
                    (12, protection_hint),
                ]),
            ],
        }
        defaults = {
            'enabled': False, 'p115_instance': 'P115Disk', 'source_cid': '', 'target_cid': '', 'cron': '',
            'stable_seconds': 600, 'max_items': 20, 'delay_seconds': 2, 'dry_run': True,
            'enable_write': False, 'once': 'none', 'life_events': False, 'preview_files': '',
        }
        return [form], defaults

    def get_page(self):
        page = render_report(previous_report(self.get_data('report')))
        if getattr(self, 'config', {}).get('life_events'):
            page.insert(0, node('VAlert', self._life_status, type='info', variant='tonal', density='compact'))
        return page
    def stop_service(self):
        scheduler_sdk.remove_plugin_once_job(self.__class__.__name__, 'manual')
