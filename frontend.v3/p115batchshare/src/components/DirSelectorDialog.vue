<template>
  <v-dialog v-model="dialogModel" max-width="760" scrollable>
    <v-card>
      <v-card-title class="d-flex align-center justify-space-between">
        <div class="d-flex align-center">
          <v-icon icon="mdi-folder-network-outline" color="primary" class="mr-2" />
          <span>选择 115 网盘文件夹</span>
        </div>
        <v-btn icon="mdi-close" variant="text" size="small" @click="dialogModel = false" />
      </v-card-title>

      <v-divider />

      <v-card-text class="pa-4">
        <!-- 面包屑导航 -->
        <div class="d-flex align-center flex-wrap mb-3 p115bs-breadcrumb-bar">
          <v-btn
            size="small"
            variant="tonal"
            color="primary"
            prepend-icon="mdi-home-outline"
            class="mr-1 mb-1"
            @click="loadDir('/')"
          >
            根目录
          </v-btn>
          <template v-for="crumb in breadcrumbs" :key="crumb.path">
            <v-icon icon="mdi-chevron-right" size="small" class="mx-1 mb-1 text-medium-emphasis" />
            <v-btn
              size="small"
              variant="text"
              class="mb-1"
              @click="loadDir(crumb.path)"
            >
              {{ crumb.name }}
            </v-btn>
          </template>
          <v-spacer />
          <v-btn
            icon="mdi-refresh"
            size="small"
            variant="text"
            :loading="loading"
            @click="loadDir(currentPath)"
          />
        </div>

        <!-- 搜索与统计 -->
        <div class="d-flex align-center mb-3 ga-2">
          <v-text-field
            v-model="keyword"
            density="compact"
            variant="outlined"
            hide-details
            clearable
            prepend-inner-icon="mdi-magnify"
            placeholder="筛选当前目录下的文件夹或资源..."
          />
          <v-chip size="small" color="primary" variant="tonal">
            {{ dirData.subdir_count }} 个子目录
          </v-chip>
          <v-chip v-if="dirData.file_count > 0" size="small" variant="tonal">
            {{ dirData.file_count }} 个文件
          </v-chip>
        </div>

        <v-alert v-if="errorMsg" type="error" variant="tonal" density="compact" class="mb-3">
          {{ errorMsg }}
        </v-alert>

        <v-progress-linear v-if="loading" indeterminate color="primary" class="mb-2" />

        <!-- 目录列表 -->
        <v-list density="compact" lines="one" class="p115bs-dir-list border rounded">
          <v-list-item
            v-if="dirData.parent_path"
            prepend-icon="mdi-arrow-up-bold-outline"
            title="返回上一级"
            :subtitle="dirData.parent_path"
            @click="loadDir(dirData.parent_path)"
          />

          <v-list-item
            v-for="item in filteredItems"
            :key="item.id"
            :class="{ 'p115bs-clickable': item.is_dir }"
            @click="item.is_dir && loadDir(item.path)"
          >
            <template #prepend>
              <v-icon
                :icon="item.is_dir ? 'mdi-folder' : 'mdi-file-video-outline'"
                :color="item.is_dir ? 'deep-purple-lighten-1' : 'grey'"
              />
            </template>

            <v-list-item-title>{{ item.name }}</v-list-item-title>

            <template #append>
              <v-chip
                v-if="item.already_shared"
                size="x-small"
                color="success"
                variant="tonal"
                class="mr-2"
              >
                已分享
              </v-chip>
              <v-btn
                v-if="item.is_dir"
                size="x-small"
                variant="tonal"
                color="primary"
                @click.stop="selectPath(item.path)"
              >
                选中此目录
              </v-btn>
            </template>
          </v-list-item>

          <v-list-item v-if="!loading && filteredItems.length === 0">
            <v-list-item-title class="text-center text-medium-emphasis py-4">
              当前目录下没有匹配的资源
            </v-list-item-title>
          </v-list-item>
        </v-list>

        <div class="text-caption text-medium-emphasis mt-3">
          提示：点击文件夹名称可进入下一级浏览；点击「选择当前目录」后，批量分享将会逐一分享该目录下的每一个子资源。
        </div>
      </v-card-text>

      <v-divider />

      <v-card-actions class="pa-3">
        <div class="text-body-2 text-truncate mr-2">
          当前路径：<strong>{{ currentPath }}</strong>
        </div>
        <v-spacer />
        <v-btn variant="text" @click="dialogModel = false">取消</v-btn>
        <v-btn
          color="primary"
          variant="elevated"
          prepend-icon="mdi-check"
          :disabled="loading"
          @click="selectPath(currentPath)"
        >
          选择当前目录
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { getPluginApiBase, unwrapApiResponse } from '../utils/api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  api: { type: Object, required: true },
  pluginId: { type: String, default: 'P115BatchShare' },
  initialPath: { type: String, default: '/' },
})

const emit = defineEmits(['update:modelValue', 'select'])

const dialogModel = computed({
  get: () => props.modelValue,
  set: (val) => emit('update:modelValue', val),
})

const loading = ref(false)
const errorMsg = ref('')
const keyword = ref('')
const currentPath = ref('/')
const dirData = ref({
  path: '/',
  cid: '0',
  parent_path: null,
  items: [],
  subdir_count: 0,
  file_count: 0,
})

const breadcrumbs = computed(() => {
  const parts = (currentPath.value || '/').split('/').filter(Boolean)
  const list = []
  let acc = ''
  for (const part of parts) {
    acc += `/${part}`
    list.push({ name: part, path: acc })
  }
  return list
})

const filteredItems = computed(() => {
  const kw = (keyword.value || '').trim().toLowerCase()
  const items = dirData.value.items || []
  if (!kw) return items
  return items.filter((item) => (item.name || '').toLowerCase().includes(kw))
})

async function loadDir(targetPath = '/') {
  loading.value = true
  errorMsg.value = ''
  keyword.value = ''
  try {
    const base = getPluginApiBase(props.pluginId)
    const raw = await props.api.get(
      `${base}/browse_dir?path=${encodeURIComponent(targetPath || '/')}`
    )
    const res = unwrapApiResponse(raw)
    if (res.success && res.data) {
      dirData.value = res.data
      currentPath.value = res.data.path || '/'
    } else {
      errorMsg.value = res.message || '读取 115 目录失败'
    }
  } catch (err) {
    errorMsg.value = err?.message || '请求 115 目录接口失败'
  } finally {
    loading.value = false
  }
}

function selectPath(path) {
  emit('select', path)
  dialogModel.value = false
}

watch(
  () => props.modelValue,
  (opened) => {
    if (opened) {
      loadDir(props.initialPath || '/')
    }
  }
)
</script>

<style scoped>
.p115bs-dir-list {
  max-height: 360px;
  overflow-y: auto;
}
.p115bs-clickable {
  cursor: pointer;
}
</style>
