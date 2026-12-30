self.addEventListener('push', (event) => {
  let payload = {
    title: 'PulseJournal',
    body: 'Heute schon gejournaled? 60 Sekunden einsprechen reichen.',
    url: '/journal/',
    tag: 'pulsejournal-reminder',
  }

  if (event.data) {
    try {
      const parsed = event.data.json()
      payload = {
        title: parsed.title || payload.title,
        body: parsed.body || payload.body,
        url: parsed.url || payload.url,
        tag: parsed.tag || payload.tag,
      }
    } catch {
      const txt = event.data.text()
      if (txt) payload.body = txt
    }
  }

  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: '/journal/favicon.svg',
      badge: '/journal/favicon.svg',
      tag: payload.tag,
      renotify: true,
      data: { url: payload.url },
    })
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const targetUrl = event.notification.data?.url || '/journal/'

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client && client.url.includes('/journal')) {
          return client.focus()
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl)
      }
      return undefined
    })
  )
})
