<template>
  <div class="p115bs-page">
    <!-- 顶部控制与实时进度卡片 -->
    <v-card variant="flat" class="mb-4 border">
      <v-card-title class="d-flex align-center justify-space-between flex-wrap ga-2">
        <div class="d-flex align-center ga-2">
          <v-icon icon="mdi-share-all-outline" color="primary" />
          <span>115网盘批量永久分享</span>
          <v-chip size="x-small" variant="tonal" color="primary">v1.0.2</v-chip>
          <v-chip :color="statusMeta.color" size="small" variant="tonal">
            {{ statusMeta.label }}
          </v-chip>
        </div>

        <div class="d-flex align-center flex-wrap ga-2">
          <v-btn
            v-if="!isRunning"
            color="primary"
            variant="elevated"
            size="small"
            prepend-icon="mdi-play"
            :loading="starting"
            :disabled="config.target_paths.length === 0"
            @click="startTask"
          >
            开始批量分享
          </v-btn>
          <v-btn
            v-else
            color="error"
            variant="elevated"
            size="small"
            prepend-icon="mdi-stop"
            :loading="stopping"
            @click="stopTask"
          >
            停止任务
          </v-btn>
          <v-btn
            variant="tonal"
            size="small"
            prepend-icon="mdi-cog-outline"
            @click="emit('switch')"
          >
            插件配置
          </v-btn>
          <v-btn
            icon="mdi-refresh"
            variant="text"
            size="small"
            :loading="loadingAll"
            @click="refreshAll"
          />
        </div>
      </v-card-title>

      <v-divider />

      <v-card-text class="pa-4">
        <!-- 概览统计 -->
        <v-row dense class="mb-3">
          <v-col cols="6" sm="3">
            <div class="p115bs-stat-box pa-3 rounded border">
              <div class="text-caption text-medium-emphasis">本轮待分享</div>
              <div class="text-h6 font-weight-bold">
                {{ progress.processed }} / {{ progress.pending_total }}
              </div>
            </div>
          </v-col>
          <v-col cols="6" sm="3">
            <div class="p115bs-stat-box pa-3 rounded border">
              <div class="text-caption text-medium-emphasis">本轮成功</div>
              <div class="text-h6 font-weight-bold text-success">{{ progress.succeeded }}</div>
            </div>
          </v-col>
          <v-col cols="6" sm="3">
            <div class="p115bs-stat-box pa-3 rounded border">
              <div class="text-caption text-medium-emphasis">跳过已分享</div>
              <div class="text-h6 font-weight-bold text-info">{{ progress.skipped }}</div>
            </div>
          </v-col>
          <v-col cols="6" sm="3">
            <div class="p115bs-stat-box pa-3 rounded border">
              <div class="text-caption text-medium-emphasis">分享间隔 / 下次倒计时</div>
              <div class="text-h6 font-weight-bold">
                <span v-if="isRunning && progress.remaining_wait_seconds > 0" class="text-primary">
                  {{ formatCountdown(progress.remaining_wait_seconds) }}
                </span>
                <span v-else>{{ config.interval_minutes }} 分钟</span>
              </div>
            </div>
          </v-col>
        </v-row>

        <!-- 进度条 -->
        <div v-if="progress.pending_total > 0 || isRunning" class="mb-3">
          <div class="d-flex justify-space-between text-caption mb-1">
            <span>
              <template v-if="progress.current_item">
                正在处理：<strong>{{ progress.current_item }}</strong>
              </template>
              <template v-else-if="progress.next_share_at">
                等待下次分享（预计 {{ progress.next_share_at }}）
              </template>
              <template v-else>
                进度：{{ progressPercent }}%
              </template>
            </span>
            <span>{{ progressPercent }}%</span>
          </div>
          <v-progress-linear
            :model-value="progressPercent"
            :indeterminate="isRunning && progress.pending_total === 0"
            color="primary"
            height="8"
            rounded
          />
        </div>

        <v-alert
          v-if="progress.last_error"
          type="error"
          variant="tonal"
          density="compact"
          class="mb-3"
        >
          {{ progress.last_error }}
        </v-alert>

        <!-- 已选网盘目录及预览 -->
        <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-2">
          <div class="text-subtitle-2 font-weight-medium">
            已选网盘目录（{{ config.target_paths.length }} 个）
          </div>
          <div class="text-caption text-medium-emphasis">
            提取码策略：{{ config.custom_password ? `固定密码 (${config.custom_password})` : '115 随机 4 位密码' }}
            · 有效期：永久有效
          </div>
        </div>

        <div v-if="config.target_paths.length > 0" class="d-flex flex-wrap ga-2 mb-3">
          <v-chip
            v-for="path in config.target_paths"
            :key="path"
            color="primary"
            variant="tonal"
            prepend-icon="mdi-folder-outline"
            @click="previewFolder(path)"
          >
            {{ path }}
            <v-icon icon="mdi-eye-outline" size="small" class="ml-1" />
          </v-chip>
        </div>
        <v-alert v-else type="warning" variant="tonal" density="compact" class="mb-3">
          尚未配置待分享的 115 网盘文件夹，请先点击右上角「插件配置」选择目录。
        </v-alert>

        <!-- 目录预览区域 -->
        <v-card v-if="previewState.path" variant="tonal" class="mb-3 pa-3">
          <div class="d-flex align-center justify-space-between mb-2">
            <div class="text-body-2 font-weight-medium">
              目录预览：{{ previewState.path }}（共 {{ previewTargets.length }} 个待处理资源）
            </div>
            <v-btn
              icon="mdi-close"
              size="x-small"
              variant="text"
              @click="previewState.path = ''"
            />
          </div>
          <v-progress-linear v-if="previewState.loading" indeterminate color="primary" class="mb-2" />
          <div v-else-if="previewState.error" class="text-caption text-error">
            {{ previewState.error }}
          </div>
          <div v-else class="d-flex flex-wrap ga-2">
            <v-chip
              v-for="item in previewTargets"
              :key="item.id"
              size="small"
              :color="item.already_shared ? 'success' : 'default'"
              variant="outlined"
              :prepend-icon="item.is_dir ? 'mdi-folder' : 'mdi-file-outline'"
            >
              {{ item.name }}
              <span v-if="item.already_shared" class="ml-1">（已分享）</span>
            </v-chip>
            <span v-if="previewTargets.length === 0" class="text-caption text-medium-emphasis">
              该目录下没有符合条件的子资源
            </span>
          </div>
        </v-card>

        <!-- 实时运行日志 -->
        <v-expansion-panels v-if="progress.recent_logs.length > 0" variant="accordion">
          <v-expansion-panel :title="`运行日志（最近 ${progress.recent_logs.length} 条）`">
            <v-expansion-panel-text>
              <pre class="p115bs-log-box pa-3 rounded">{{ progress.recent_logs.join('\n') }}</pre>
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>
      </v-card-text>
    </v-card>

    <!-- 历史分享链接列表 -->
    <v-card variant="flat" class="border">
      <v-card-title class="d-flex align-center justify-space-between flex-wrap ga-2">
        <div class="d-flex align-center ga-2">
          <v-icon icon="mdi-link-variant" color="primary" />
          <span>已生成的永久分享链接（{{ history.total }}）</span>
        </div>

        <div class="d-flex align-center flex-wrap ga-2">
          <v-btn
            size="small"
            variant="tonal"
            color="primary"
            prepend-icon="mdi-content-copy"
            :disabled="history.total === 0"
            @click="copyAllLinks"
          >
            复制全部链接
          </v-btn>
          <v-btn
            size="small"
            variant="tonal"
            prepend-icon="mdi-bell-ring-outline"
            :loading="resending"
            :disabled="history.total === 0"
            @click="resendSummary"
          >
            重发汇总通知
          </v-btn>
          <v-btn
            size="small"
            variant="text"
            color="error"
            prepend-icon="mdi-delete-sweep-outline"
            :disabled="history.total === 0 || isRunning"
            @click="clearHistory()"
          >
            清空历史
          </v-btn>
        </div>
      </v-card-title>

      <v-divider />

      <v-card-text class="pa-0">
        <v-table v-if="history.records.length > 0" density="comfortable">
          <thead>
            <tr>
              <th>资源名称</th>
              <th>所属目录</th>
              <th>永久分享链接</th>
              <th>提取码</th>
              <th>分享时间</th>
              <th class="text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="rec in history.records" :key="rec.file_id">
              <td class="font-weight-medium">{{ rec.name }}</td>
              <td class="text-caption text-medium-emphasis">{{ rec.parent_path }}</td>
              <td>
                <a
                  :href="rec.share_url"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="p115bs-link"
                >
                  {{ rec.share_url }}
                </a>
              </td>
              <td>
                <v-chip size="x-small" color="primary" variant="tonal">
                  {{ rec.receive_code }}
                </v-chip>
              </td>
              <td class="text-caption text-medium-emphasis">{{ rec.shared_at }}</td>
              <td class="text-right">
                <v-btn
                  icon="mdi-content-copy"
                  size="x-small"
                  variant="text"
                  title="复制该条链接"
                  @click="copySingleLink(rec)"
                />
                <v-btn
                  icon="mdi-delete-outline"
                  size="x-small"
                  variant="text"
                  color="error"
                  title="删除记录（允许重新分享）"
                  :disabled="isRunning"
                  @click="clearHistory(rec.file_id)"
                />
              </td>
            </tr>
          </tbody>
        </v-table>
        <div v-else class="text-center text-medium-emphasis py-8">
          暂无分享记录，点击上方「开始批量分享」即可生成永久分享链接。
        </div>
      </v-card-text>
    </v-card>

    <v-snackbar v-model="snackbar.show" :color="snackbar.color" :timeout="2800">
      {{ snackbar.text }}
    </v-snackbar>
  </div>
</template>

<script setup>
import { computed, inject, onMounted, onUnmounted, ref } from 'vue'
import {
  copyToClipboard,
  formatCountdown,
  getPluginApiBase,
  unwrapApiResponse,
} from '../utils/api'

const props = defineProps({
  api: { type: Object, required: true },
  pluginId: { type: String, default: 'P115BatchShare' },
  sourcePluginId: { type: String, default: 'P115BatchShare' },
  hostSdk: { type: Object, default: null },
})

const emit = defineEmits(['action', 'switch', 'close'])
const hostToast = inject('moviepilot:toast', null)

const effectivePluginId = computed(() => props.pluginId || 'P115BatchShare')

const loadingAll = ref(false)
const starting = ref(false)
const stopping = ref(false)
const resending = ref(false)
let pollTimer = null

const config = ref({
  enabled: true,
  target_paths: [],
  interval_minutes: 3,
  custom_password: '',
  include_files: false,
  skip_shared: true,
})

const progress = ref({
  status: 'idle',
  total: 0,
  pending_total: 0,
  processed: 0,
  succeeded: 0,
  skipped: 0,
  failed: 0,
  current_item: '',
  current_folder: '',
  next_share_at: null,
  remaining_wait_seconds: 0,
  last_error: '',
  recent_logs: [],
  current_results: [],
  failed_items: [],
})

const history = ref({
  total: 0,
  records: [],
  summary_text: '',
})

const previewState = ref({
  path: '',
  loading: false,
  error: '',
  items: [],
})

const snackbar = ref({ show: false, text: '', color: 'success' })

function notifyToast(text, type = 'success') {
  const sdkToast = props.hostSdk?.ui?.toast || hostToast
  if (sdkToast && typeof sdkToast[type] === 'function') {
    sdkToast[type](text)
    return
  }
  snackbar.value = { show: true, text, color: type }
}

const isRunning = computed(() =>
  ['running', 'stopping'].includes(progress.value.status)
)

const statusMeta = computed(() => {
  const map = {
    idle: { label: '空闲', color: 'default' },
    running: { label: '分享进行中', color: 'primary' },
    stopping: { label: '正在停止...', color: 'warning' },
    completed: { label: '已完成', color: 'success' },
    stopped: { label: '已停止', color: 'warning' },
    failed: { label: '异常终止', color: 'error' },
  }
  return map[progress.value.status] || map.idle
})

const progressPercent = computed(() => {
  const total = Number(progress.value.pending_total) || 0
  if (total <= 0) return progress.value.status === 'completed' ? 100 : 0
  return Math.min(100, Math.round(((Number(progress.value.processed) || 0) / total) * 100))
})

const previewTargets = computed(() => {
  const items = previewState.value.items || []
  if (config.value.include_files) return items
  return items.filter((item) => item.is_dir)
})

async function fetchConfig() {
  const base = getPluginApiBase(effectivePluginId.value)
  const res = unwrapApiResponse(await props.api.get(`${base}/config`))
  if (res.success && res.data) {
    config.value = { ...config.value, ...res.data }
  }
}

async function fetchStatus() {
  const base = getPluginApiBase(effectivePluginId.value)
  const prevSucceeded = progress.value.succeeded
  const prevStatus = progress.value.status
  const res = unwrapApiResponse(await props.api.get(`${base}/task_status`))
  if (res.success && res.data) {
    progress.value = { ...progress.value, ...res.data }
    if (res.data.succeeded !== prevSucceeded || res.data.status !== prevStatus) {
      await fetchHistory()
    }
    syncPolling()
  }
}

async function fetchHistory() {
  const base = getPluginApiBase(effectivePluginId.value)
  const res = unwrapApiResponse(await props.api.get(`${base}/history`))
  if (res.success && res.data) {
    history.value = res.data
  }
}

function syncPolling() {
  if (isRunning.value) {
    if (!pollTimer) {
      pollTimer = setInterval(() => {
        fetchStatus().catch(() => {})
      }, 3000)
    }
  } else if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function refreshAll() {
  loadingAll.value = true
  try {
    await Promise.all([fetchConfig(), fetchStatus(), fetchHistory()])
  } finally {
    loadingAll.value = false
  }
}

async function startTask() {
  starting.value = true
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const res = unwrapApiResponse(await props.api.post(`${base}/start`, {}))
    if (res.success) {
      notifyToast(res.message || '批量分享任务已启动', 'success')
      await fetchStatus()
    } else {
      notifyToast(res.message || '启动任务失败', 'error')
    }
  } catch (err) {
    notifyToast(err?.message || '启动任务请求失败', 'error')
  } finally {
    starting.value = false
  }
}

async function stopTask() {
  stopping.value = true
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const res = unwrapApiResponse(await props.api.post(`${base}/stop`, {}))
    notifyToast(res.message || '已发送停止指令', res.success ? 'warning' : 'error')
    await fetchStatus()
  } catch (err) {
    notifyToast(err?.message || '停止任务请求失败', 'error')
  } finally {
    stopping.value = false
  }
}

async function previewFolder(path) {
  previewState.value = { path, loading: true, error: '', items: [] }
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const res = unwrapApiResponse(
      await props.api.get(`${base}/browse_dir?path=${encodeURIComponent(path)}`)
    )
    if (res.success && res.data) {
      previewState.value.items = res.data.items || []
    } else {
      previewState.value.error = res.message || '预览目录失败'
    }
  } catch (err) {
    previewState.value.error = err?.message || '预览目录请求失败'
  } finally {
    previewState.value.loading = false
  }
}

async function copySingleLink(rec) {
  const text = `${rec.name}\n链接：${rec.share_url}\n提取码：${rec.receive_code}`
  const ok = await copyToClipboard(text)
  notifyToast(ok ? `已复制「${rec.name}」的分享链接` : '复制失败，请手动复制', ok ? 'success' : 'error')
}

async function copyAllLinks() {
  const ok = await copyToClipboard(history.value.summary_text)
  notifyToast(ok ? `已复制全部 ${history.value.total} 条永久分享链接` : '复制失败', ok ? 'success' : 'error')
}

async function resendSummary() {
  resending.value = true
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const res = unwrapApiResponse(await props.api.post(`${base}/history/send_summary`, {}))
    notifyToast(res.message || '已发送汇总通知', res.success ? 'success' : 'error')
  } catch (err) {
    notifyToast(err?.message || '发送汇总通知失败', 'error')
  } finally {
    resending.value = false
  }
}

async function clearHistory(fileId = null) {
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const payload = fileId ? { file_id: fileId } : {}
    const res = unwrapApiResponse(await props.api.post(`${base}/history/clear`, payload))
    notifyToast(res.message || '历史记录已更新', res.success ? 'success' : 'error')
    await fetchHistory()
  } catch (err) {
    notifyToast(err?.message || '更新历史记录失败', 'error')
  }
}

onMounted(async () => {
  await refreshAll()
})

onUnmounted(() => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
})
</script>

<style scoped>
.p115bs-page {
  width: 100%;
}
.p115bs-log-box {
  max-height: 240px;
  overflow-y: auto;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  background: rgba(128, 128, 128, 0.08);
}
.p115bs-link {
  color: inherit;
  text-decoration: underline;
  word-break: break-all;
}
</style>
