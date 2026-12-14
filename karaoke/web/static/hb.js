// Presence heartbeat for the control panel: "this device is here, on this page". Every 25 s, and when the tab shows up again.
(function () {
  function ping() {
    try {
      fetch('/api/hb?p=' + encodeURIComponent(location.pathname), { method: 'POST', keepalive: true }).catch(function () {});
    } catch (e) {}
  }
  ping();
  setInterval(ping, 25000);
  document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'visible') ping(); });
})();
