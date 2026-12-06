<template>
  <div class="p115bs-config">
    <v-card variant="flat" class="mb-4 border">
      <v-card-title class="d-flex align-center justify-space-between">
        <div class="d-flex align-center">
          <v-icon icon="mdi-share-variant-outline" color="primary" class="mr-2" />
          <span>115网盘批量分享配置</span>
        </div>
        <div class="d-flex align-center ga-2">
          <v-btn
            size="small"
            variant="tonal"
            prepend-icon="mdi-view-dashboard-outline"
            @click="emit('switch')"
          >
            任务控制台
          </v-btn>
          <v-btn
            size="small"
            color="primary"
            variant="elevated"
            prepend-icon="mdi-content-save-outline"
            :loading="saving"
            @click="saveConfig"
          >
            保存配置
          </v-btn>
        </div>
      </v-card-title>

      <v-divider />

      <v-card-text class="pa-4">
        <!-- Cookie 复用状态卡片 -->
        <v-alert
          :type="cookieAlertType"
          variant="tonal"
          density="comfortable"
          class="mb-4"
        >
          <div class="d-flex align-center justify-space-between flex-wrap ga-2">
            <div>
              <div class="font-weight-medium">
                {{ cookieStatus.source_label || '正在检测 115网盘STRM助手 Cookie...' }}
                <v-chip
                  v-if="cookieStatus.valid && (cookieStatus.user_name || cookieStatus.user_id)"
                  size="x-small"
                  color="success"
                  variant="flat"
                  class="ml-2"
                >
                  {{ cookieStatus.user_name || `UID: ${cookieStatus.user_id}` }}
                </v-chip>
              </div>
              <div class="text-caption mt-1">{{ cookieStatus.message }}</div>
            </div>
            <v-btn
              size="small"
              variant="outlined"
              prepend-icon="mdi-refresh"
              :loading="checkingCookie"
              @click="checkCookieStatus"
            >
              重新检测
            </v-btn>
          </div>
        </v-alert>

        <!-- 基础开关与 Cookie 来源 -->
        <v-row dense class="mb-2">
          <v-col cols="12" md="4">
            <v-switch
              v-model="form.enabled"
              color="primary"
              label="启用插件"
              hide-details
            />
          </v-col>
          <v-col cols="12" md="8">
            <v-select
              v-if="strmInstanceItems.length > 0"
              v-model="form.strm_plugin_id"
              :items="strmInstanceItems"
              item-title="label"
              item-value="value"
              label="优先复用的 115网盘STRM助手 实例"
              density="compact"
              variant="outlined"
              hide-details
            />
            <v-text-field
              v-else
              v-model="form.strm_plugin_id"
              label="优先复用的 115网盘STRM助手 实例 ID"
              placeholder="P115StrmHelper"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
        </v-row>

        <v-expansion-panels variant="accordion" class="my-3">
          <v-expansion-panel title="备用 115 Cookie（可选，留空即自动复用 115网盘STRM助手）">
            <v-expansion-panel-text>
              <v-textarea
                v-model="form.manual_cookies"
                label="手动覆盖 115 Cookie"
                placeholder="默认留空以自动复用 P115StrmHelper 的 Cookie；仅在需要指定其他账号时填写"
                rows="2"
                auto-grow
                variant="outlined"
                density="compact"
                hide-details
              />
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>

        <v-divider class="my-4" />

        <!-- 目标网盘文件夹选择 -->
        <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-2">
          <div>
            <div class="text-subtitle-1 font-weight-medium">待分享的 115 网盘文件夹</div>
            <div class="text-caption text-medium-emphasis">
              将对以下每个选中目录内的直接子资源逐个创建永久分享（例如选中 <code>/影视/电视剧/港剧</code>，其下有 3 个剧集目录则分享 3 次）
            </div>
          </div>
          <v-btn
            color="primary"
            variant="tonal"
            size="small"
            prepend-icon="mdi-folder-search-outline"
            :disabled="!cookieStatus.available"
            @click="dirDialogOpen = true"
          >
            浏览 115 网盘目录
          </v-btn>
        </div>

        <div class="d-flex align-center ga-2 mb-3">
          <v-text-field
            v-model="manualPathInput"
            density="compact"
            variant="outlined"
            hide-details
            placeholder="也可手动输入网盘目录路径，例如 /影视/电视剧/港剧"
            @keyup.enter="addManualPath"
          />
          <v-btn variant="tonal" size="small" prepend-icon="mdi-plus" @click="addManualPath">
            添加
          </v-btn>
        </div>

        <div v-if="form.target_paths.length > 0" class="d-flex flex-wrap ga-2 mb-4">
          <v-chip
            v-for="path in form.target_paths"
            :key="path"
            color="primary"
            variant="tonal"
            closable
            prepend-icon="mdi-folder"
            @click:close="removeTargetPath(path)"
          >
            {{ path }}
          </v-chip>
        </div>
        <v-alert v-else type="info" variant="tonal" density="compact" class="mb-4">
          暂未选择任何 115 网盘目录，请点击上方「浏览 115 网盘目录」按钮选择。
        </v-alert>

        <v-divider class="my-4" />

        <!-- 分享策略配置 -->
        <div class="text-subtitle-1 font-weight-medium mb-3">分享参数与通知设置</div>

        <v-row dense>
          <v-col cols="12" md="4">
            <v-text-field
              v-model.number="form.interval_minutes"
              type="number"
              min="0"
              max="1440"
              step="0.5"
              label="分享间隔（分钟）"
              hint="默认每 3 分钟分享 1 个，防止触发 115 风控"
              persistent-hint
              density="compact"
              variant="outlined"
            />
          </v-col>

          <v-col cols="12" md="4">
            <v-text-field
              v-model="form.custom_password"
              label="自定义提取码（4 位，可选）"
              placeholder="留空则自动使用 115 随机 4 位密码"
              maxlength="4"
              :error-messages="passwordError"
              hint="仅支持 4 位英文字母或数字"
              persistent-hint
              density="compact"
              variant="outlined"
              clearable
            />
          </v-col>

          <v-col cols="12" md="4">
            <v-text-field
              v-model.number="form.max_retries"
              type="number"
              min="0"
              max="5"
              step="1"
              label="单条失败重试次数"
              hint="网络波动时自动重试，默认 1 次"
              persistent-hint
              density="compact"
              variant="outlined"
            />
          </v-col>
        </v-row>

        <v-row dense class="mt-2">
          <v-col cols="12" md="6">
            <v-text-field
              v-model="form.notify_title_prefix"
              label="通知标题前缀"
              placeholder="115网盘批量分享"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
        </v-row>

        <v-row dense class="mt-2">
          <v-col cols="12" sm="6" md="3">
            <v-switch
              v-model="form.skip_shared"
              color="primary"
              label="跳过已分享资源"
              density="compact"
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-switch
              v-model="form.include_files"
              color="primary"
              label="同时分享直接子文件"
              density="compact"
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-switch
              v-model="form.notify_each"
              color="primary"
              label="每成功一个即通知"
              density="compact"
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6" md="3">
            <v-switch
              v-model="form.notify_summary"
              color="primary"
              label="全部完成后汇总通知"
              density="compact"
              hide-details
            />
          </v-col>
        </v-row>
      </v-card-text>
    </v-card>

    <DirSelectorDialog
      v-model="dirDialogOpen"
      :api="api"
      :plugin-id="effectivePluginId"
      :initial-path="lastSelectedPath"
      @select="onSelectDir"
    />

    <v-snackbar v-model="snackbar.show" :color="snackbar.color" :timeout="2800">
      {{ snackbar.text }}
    </v-snackbar>
  </div>
</template>

<script setup>
import { computed, inject, onMounted, ref } from 'vue'
import DirSelectorDialog from './DirSelectorDialog.vue'
import { getPluginApiBase, unwrapApiResponse } from '../utils/api'

const props = defineProps({
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, required: true },
  pluginId: { type: String, default: 'P115BatchShare' },
  sourcePluginId: { type: String, default: 'P115BatchShare' },
  hostSdk: { type: Object, default: null },
})

const emit = defineEmits(['save', 'close', 'switch'])
const hostToast = inject('moviepilot:toast', null)

const effectivePluginId = computed(() => props.pluginId || 'P115BatchShare')

const defaultForm = () => ({
  enabled: true,
  strm_plugin_id: 'P115StrmHelper',
  manual_cookies: '',
  target_paths: [],
  interval_minutes: 3,
  custom_password: '',
  include_files: false,
  skip_shared: true,
  max_retries: 1,
  notify_each: true,
  notify_summary: true,
  notify_title_prefix: '115网盘批量分享',
})

const form = ref({ ...defaultForm(), ...(props.initialConfig || {}) })
const saving = ref(false)
const checkingCookie = ref(false)
const dirDialogOpen = ref(false)
const manualPathInput = ref('')

const cookieStatus = ref({
  available: false,
  valid: false,
  source: '',
  source_label: '',
  user_name: '',
  user_id: '',
  message: '',
  strm_instances: [],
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

const cookieAlertType = computed(() => {
  if (cookieStatus.value.valid) return 'success'
  if (cookieStatus.value.available) return 'warning'
  return 'error'
})

const strmInstanceItems = computed(() => {
  return (cookieStatus.value.strm_instances || []).map((item) => ({
    value: item.instance_id,
    label: `${item.name} (${item.instance_id})${item.has_cookie ? ' · 含 Cookie' : ' · 无 Cookie'}`,
  }))
})

const passwordError = computed(() => {
  const pw = (form.value.custom_password || '').trim()
  if (!pw) return ''
  return /^[A-Za-z0-9]{4}$/.test(pw) ? '' : '提取码必须为 4 位英文字母或数字'
})

const lastSelectedPath = computed(() => {
  const paths = form.value.target_paths || []
  return paths.length > 0 ? paths[paths.length - 1] : '/'
})

function normalizePath(p) {
  let cleaned = (p || '').trim().replace(/\\/g, '/')
  if (!cleaned) return ''
  if (!cleaned.startsWith('/')) cleaned = '/' + cleaned
  cleaned = cleaned.replace(/\/+/g, '/')
  if (cleaned.length > 1 && cleaned.endsWith('/')) cleaned = cleaned.slice(0, -1)
  return cleaned
}

function onSelectDir(path) {
  const norm = normalizePath(path)
  if (!norm) return
  if (!Array.isArray(form.value.target_paths)) {
    form.value.target_paths = []
  }
  if (!form.value.target_paths.includes(norm)) {
    form.value.target_paths.push(norm)
    notifyToast(`已添加目录：${norm}`, 'info')
  } else {
    notifyToast(`目录已在列表中：${norm}`, 'info')
  }
}

function addManualPath() {
  const norm = normalizePath(manualPathInput.value)
  if (!norm) return
  onSelectDir(norm)
  manualPathInput.value = ''
}

function removeTargetPath(path) {
  form.value.target_paths = (form.value.target_paths || []).filter((item) => item !== path)
}

async function loadConfig() {
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const raw = await props.api.get(`${base}/config`)
    const res = unwrapApiResponse(raw)
    if (res.success && res.data) {
      form.value = { ...defaultForm(), ...res.data }
    }
  } catch (_) {
    // 保留 initialConfig
  }
}

async function checkCookieStatus() {
  checkingCookie.value = true
  try {
    const base = getPluginApiBase(effectivePluginId.value)
    const params = new URLSearchParams()
    if (form.value.strm_plugin_id) {
      params.set('strm_plugin_id', form.value.strm_plugin_id)
    }
    if (form.value.manual_cookies) {
      params.set('manual_cookies', form.value.manual_cookies)
    }
    const raw = await props.api.get(`${base}/cookie_status?${params.toString()}`)
    const res = unwrapApiResponse(raw)
    if (res.success && res.data) {
      cookieStatus.value = res.data
    }
  } catch (err) {
    cookieStatus.value.message = err?.message || '检测 Cookie 状态失败'
  } finally {
    checkingCookie.value = false
  }
}

async function saveConfig() {
  if (passwordError.value) {
    notifyToast(passwordError.value, 'error')
    return
  }
  saving.value = true
  try {
    const payload = {
      ...form.value,
      custom_password: (form.value.custom_password || '').trim(),
      interval_minutes: Math.max(0, Number(form.value.interval_minutes) || 0),
      max_retries: Math.max(0, Math.min(5, Number(form.value.max_retries) || 0)),
    }
    const base = getPluginApiBase(effectivePluginId.value)
    const raw = await props.api.post(`${base}/config`, payload)
    const res = unwrapApiResponse(raw)
    if (res.success) {
      form.value = { ...defaultForm(), ...(res.data || payload) }
      emit('save', { ...form.value })
      notifyToast('配置保存成功', 'success')
      await checkCookieStatus()
    } else {
      notifyToast(res.message || '保存配置失败', 'error')
    }
  } catch (err) {
    notifyToast(err?.message || '保存配置请求失败', 'error')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await loadConfig()
  await checkCookieStatus()
})
</script>

<style scoped>
.p115bs-config {
  width: 100%;
}
</style>
