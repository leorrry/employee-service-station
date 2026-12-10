/* 职工服务小站 Service Worker（2026.8.4）—— 消息推送 */
self.addEventListener('install', function (e) {
  self.skipWaiting();
});
self.addEventListener('activate', function (e) {
  e.waitUntil(self.clients.claim());
});

self.addEventListener('push', function (e) {
  var data = {};
  try {
    data = e.data ? e.data.json() : {};
  } catch (err) {}
  var title = data.title || '职工服务小站';
  var opts = {
    body: data.body || '',
    icon: '/static/icon-192.png',
    badge: '/static/icon-72.png',
    tag: data.tag || 'station',
    data: { url: data.url || '/' },
    requireInteraction: false
  };
  e.waitUntil(self.registration.showNotification(title, opts));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
      for (var i = 0; i < list.length; i++) {
        if ('focus' in list[i]) {
          try { list[i].navigate(url); } catch (err) {}
          return list[i].focus();
        }
      }
      return clients.openWindow(url);
    })
  );
});
