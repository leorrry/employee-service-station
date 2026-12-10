/*!
 * share-file.js — 小站统一的「文件下载/分享」入口（2026.11.4）
 *
 * 干什么：
 *   手机上点下载，直接弹系统分享面板（微信、钉钉、存储到文件都在里面），
 *   不用先进浏览器文件预览页、也就不会出现"进去回不来"。
 *   浏览器不吃这套时，自动退回原来的新窗口下载，行为不变。
 *
 * 用法：
 *   <a href="/x/y.docx" onclick="return SF.open(this.href, 'y.docx')">下载</a>
 *   SF.open(url, 文件名)             GET 链接
 *   SF.shareBlob(blob, 'a.docx')     已经有 blob（比如 POST 生成的）
 *
 * 记住的坑：
 *   1. navigator.share 要"瞬时用户激活"，fetch 拖太久会过期 → 第二次点击命中缓存、同步分享。
 *   2. 微信内置浏览器以前不支持 Web Share，现在实测可以用；不要按 UA 屏蔽微信。
 *   3. 分享失败要静默降级到新窗口下载，别让用户卡住。
 */
(function (w, d) {
  'use strict';

  /* 真的能分享文件吗？必须用真实 File 探 canShare，单看 'share' in navigator 不准 */
  var CAN = (function () {
    try {
      var f = new File([new Uint8Array([37, 80, 68, 70])], 't.pdf', { type: 'application/pdf' });
      var ok = !!(navigator.canShare && navigator.canShare({ files: [f] }));
      var mobile = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent);
      return ok && mobile;
    } catch (e) { return false; }
  })();

  var cache = {};

  function toast(msg) {
    try {
      var el = d.getElementById('sfToast');
      if (!el) {
        el = d.createElement('div');
        el.id = 'sfToast';
        el.style.cssText = 'position:fixed;left:50%;bottom:96px;transform:translateX(-50%);' +
          'background:rgba(20,20,24,.92);color:#fff;font-size:13px;line-height:1.45;' +
          'padding:9px 16px;border-radius:20px;z-index:2147483647;max-width:78%;' +
          'text-align:center;opacity:0;transition:opacity .2s;pointer-events:none;' +
          'font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif';
        (d.body || d.documentElement).appendChild(el);
      }
      el.textContent = msg;
      el.style.opacity = '1';
      clearTimeout(el._t);
      el._t = setTimeout(function () { el.style.opacity = '0'; }, 2200);
    } catch (e) {}
  }

  function openRaw(url) {
    var win = null;
    try { win = (w.top || w).open(url, '_blank'); } catch (e) { win = null; }
    if (!win) { try { w.location.href = url; } catch (e2) {} }
  }

  function nameFrom(url, cd) {
    if (cd) {
      var m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd);
      if (m) { try { return decodeURIComponent(m[1]); } catch (e) { return m[1]; } }
    }
    var p = (url.split('?')[0] || '').split('/').pop() || 'file';
    try { return decodeURIComponent(p); } catch (e) { return p; }
  }

  function doShare(blob, name) {
    try {
      var f = new File([blob], name || 'file', { type: blob.type || 'application/octet-stream' });
      var p = navigator.share({ files: [f], title: name || '' });
      if (p && p.catch) {
        p.catch(function (err) {
          if (err && err.name === 'AbortError') return;              /* 用户自己取消，不算失败 */
          if (err && err.name === 'NotAllowedError') { toast('文件已就绪，再点一次'); return; }
          toast('分享没成功，正在重新下载');
          openRaw(URL.createObjectURL(blob));
        });
      }
    } catch (e) {
      toast('分享没成功，正在重新下载');
      try { openRaw(URL.createObjectURL(blob)); } catch (e2) {}
    }
  }

  /** 已经有 blob 的时候用这个（比如 POST 生成的 Word） */
  function shareBlob(blob, name) {
    if (!CAN) { fallbackBlob(blob, name); return; }
    doShare(blob, name);
  }

  function fallbackBlob(blob, name) {
    try {
      var a = d.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = name || 'file';
      d.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1500);
    } catch (e) { toast('下载失败'); }
  }

  /**
   * 主入口：GET 链接
   * @param {string} url
   * @param {string} [name] 文件名（不给就从 Content-Disposition / URL 里取）
   * @returns {boolean} 返回 false，方便 onclick="return SF.open(...)" 拦住默认跳转
   */
  function open(url, name) {
    if (!url) return false;
    if (!CAN) { openRaw(url); return false; }

    var hit = cache[url];
    if (hit && hit.blob) { doShare(hit.blob, hit.name); return false; }   /* 二次点击：同步，手势还在 */

    toast('正在准备文件…');
    fetch(url, { credentials: 'same-origin' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        var cd = r.headers.get('Content-Disposition') || '';
        var ct = r.headers.get('Content-Type') || '';
        var fn = name || nameFrom(url, cd);
        return r.blob().then(function (b) {
          if (!b.type && ct) { try { b = new Blob([b], { type: ct }); } catch (e) {} }
          return { blob: b, name: fn };
        });
      })
      .then(function (o) {
        cache[url] = o;
        if (navigator.userActivation && navigator.userActivation.isActive === false) {
          toast('文件已就绪，再点一次');
          return;
        }
        doShare(o.blob, o.name);
      })
      .catch(function () {
        toast('改为直接下载');
        openRaw(url);
      });
    return false;
  }

  w.SF = { canShare: CAN, open: open, shareBlob: shareBlob, save: fallbackBlob, toast: toast };
})(window, document);
