export function unwrapApiResponse(raw) {
  if (!raw) {
    return { success: false, message: '未收到服务器响应', data: null }
  }
  if (typeof raw.success === 'boolean') {
    return raw
  }
  if (raw.data && typeof raw.data.success === 'boolean') {
    return raw.data
  }
  return { success: true, message: '', data: raw }
}

export function getPluginApiBase(pluginId) {
  return `plugin/${pluginId || 'P115BatchShare'}`
}

export async function copyToClipboard(text) {
  if (!text) return false
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch (_) {
    // fallback below
  }
  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.focus()
    textarea.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(textarea)
    return ok
  } catch (_) {
    return false
  }
}

export function formatCountdown(seconds) {
  const sec = Math.max(0, Number(seconds) || 0)
  const mins = Math.floor(sec / 60)
  const rem = sec % 60
  return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`
}
