// Old-style JavaScript on purpose: this has to run on the browsers it turns away.
(function () {
  var ua = navigator.userAgent;
  function below(re, major, minor) {
    var m = ua.match(re);
    return !!m && (+m[1] < major || (+m[1] === major && +(m[2] || 0) < minor));
  }
  var old = /iPhone|iPad|iPod/.test(ua) ? below(/OS (\d+)_(\d+)/, 16, 4)  // every iOS browser uses the system's engine
    : /Firefox\//.test(ua) ? below(/Firefox\/(\d+)/, 114, 0)  // first with module workers
    : /Chrome\//.test(ua) ? below(/Chrome\/(\d+)/, 112, 0)
    : below(/Version\/(\d+)\.(\d+).*Safari/, 16, 4);
  window.tooOld = old || !window.WebAssembly || !window.Promise || !navigator.locks;
  if (window.tooOld) location.replace('update.html');
})();
