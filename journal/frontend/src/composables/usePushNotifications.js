import { ref } from 'vue'

function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const rawData = window.atob(base64)
  const outputArray = new Uint8Array(rawData.length)
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i)
  }
  return outputArray
}

function arrayBufferToBase64Url(buf) {
  const bytes = new Uint8Array(buf)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export function usePushNotifications() {
  const supported = ref(
    typeof window !== 'undefined' &&
      'serviceWorker' in navigator &&
      'PushManager' in window &&
      'Notification' in window
  )
  const isIos = ref(
    typeof navigator !== 'undefined' && /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream
  )
  const isStandalone = ref(
    typeof window !== 'undefined' &&
      (window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true)
  )

  const permission = ref(typeof Notification !== 'undefined' ? Notification.permission : 'default')
  const subscribed = ref(false)
  const loading = ref(false)
  const testing = ref(false)
  const statusMsg = ref('')
  const errMsg = ref('')
  const settings = ref({
    vapid_public_key: '',
    enabled: false,
    reminder_time: '20:30',
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Berlin',
    only_if_no_entry: true,
    last_sent_date: '',
    subscription_count: 0,
  })

  function clearFeedback() {
    statusMsg.value = ''
    errMsg.value = ''
  }

  function flashStatus(msg) {
    statusMsg.value = msg
    errMsg.value = ''
    setTimeout(() => {
      if (statusMsg.value === msg) statusMsg.value = ''
    }, 4500)
  }

  async function loadStatus() {
    try {
      const res = await fetch('/api/push/status')
      if (res.ok) {
        const data = await res.json()
        settings.value = { ...settings.value, ...data }
      }
    } catch {}

    if (!supported.value) return
    permission.value = Notification.permission
    try {
      const reg = await navigator.serviceWorker.getRegistration()
      const sub = reg ? await reg.pushManager.getSubscription() : null
      subscribed.value = Boolean(sub)
    } catch {
      subscribed.value = false
    }
  }

  async function enablePush() {
    if (!supported.value || loading.value) return
    clearFeedback()
    loading.value = true
    try {
      if (!settings.value.vapid_public_key) {
        await loadStatus()
      }
      if (!settings.value.vapid_public_key) {
        throw new Error('Server-VAPID-Key konnte nicht geladen werden.')
      }

      const perm = await Notification.requestPermission()
      permission.value = perm
      if (perm !== 'granted') {
        throw new Error('Benachrichtigungen wurden im Browser blockiert.')
      }

      const reg = await navigator.serviceWorker.ready
      let sub = await reg.pushManager.getSubscription()
      if (!sub) {
        sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(settings.value.vapid_public_key),
        })
      }

      const p256dh = arrayBufferToBase64Url(sub.getKey('p256dh'))
      const auth = arrayBufferToBase64Url(sub.getKey('auth'))
      const res = await fetch('/api/push/subscribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          endpoint: sub.endpoint,
          p256dh,
          auth,
          user_agent: navigator.userAgent || '',
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Anmeldung am Server fehlgeschlagen.')
      }
      const data = await res.json()
      settings.value = { ...settings.value, ...data }
      subscribed.value = true
      flashStatus('🔔 Push-Erinnerung aktiviert!')
    } catch (e) {
      errMsg.value = e.message || 'Push konnte nicht aktiviert werden.'
    } finally {
      loading.value = false
    }
  }

  async function disablePush() {
    if (!supported.value || loading.value) return
    clearFeedback()
    loading.value = true
    try {
      const reg = await navigator.serviceWorker.ready
      const sub = await reg.pushManager.getSubscription()
      if (sub) {
        const endpoint = sub.endpoint
        await sub.unsubscribe().catch(() => {})
        const res = await fetch('/api/push/unsubscribe', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ endpoint }),
        })
        if (res.ok) {
          const data = await res.json()
          settings.value = { ...settings.value, ...data }
        }
      }
      subscribed.value = false
      flashStatus('Push-Erinnerung deaktiviert.')
    } catch (e) {
      errMsg.value = e.message || 'Deaktivieren fehlgeschlagen.'
    } finally {
      loading.value = false
    }
  }

  async function updateSettings(partial) {
    clearFeedback()
    try {
      const res = await fetch('/api/push/settings', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(partial),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Einstellungen konnten nicht gespeichert werden.')
      }
      const data = await res.json()
      settings.value = { ...settings.value, ...data }
      flashStatus('✓ Erinnerungs-Einstellungen gespeichert.')
    } catch (e) {
      errMsg.value = e.message
    }
  }

  async function sendTestPush() {
    if (testing.value) return
    clearFeedback()
    testing.value = true
    try {
      const res = await fetch('/api/push/test', { method: 'POST' })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Test-Push fehlgeschlagen.')
      }
      const data = await res.json()
      if (data.sent > 0) {
        flashStatus(`✓ Test-Push gesendet (${data.sent} Gerät(e)).`)
      } else {
        errMsg.value = 'Push konnte keinem Gerät zugestellt werden.'
      }
    } catch (e) {
      errMsg.value = e.message
    } finally {
      testing.value = false
    }
  }

  return {
    supported,
    isIos,
    isStandalone,
    permission,
    subscribed,
    loading,
    testing,
    statusMsg,
    errMsg,
    settings,
    loadStatus,
    enablePush,
    disablePush,
    updateSettings,
    sendTestPush,
  }
}
