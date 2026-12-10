// 暗色模式 - 保存手动选择函数
// 注意：自动应用逻辑已移到页面内联脚本（防闪烁）
// 2026.8.5按业务方要求恢复全站过渡版（昨天前天的行为）：切换时所有元素平滑渐变，状态栏/顶栏/伪元素全部同步。
// 掉帧根源排查中——暂不用禁过渡/遮罩方案（副作用大）。
// 方案C(2026.8.26)：切换瞬间全站暂停所有过渡+动画(含伪元素)，600ms后恢复——防黑夜切换卡顿
// 2026.9.7玻璃加强后：backdrop-filter blur(14px)在切换背景瞬间重算整块合成层=卡顿主因。
//   方案：切换600ms内把blur降到4px(非0)，重算成本大降且不彻底消失(避免“先灭后亮”边缘闪烁)；
//   配合 box-shadow/border/background 同 .25s 过渡，边缘高光与背景同步变化。
// 2026.9.18业务方反馈“切黑夜又开始掉帧”，按历史遗留隐患再收敛：
//   ① blur 4px → 完全 none：只要还有模糊半径，切换瞬间仍要重算合成层；玻璃底下是本页渐变背景，
//      600ms 内看不出差别，切换成本砍掉一大块。
//   ② 窗口 600 → 900ms：慢机（微信X5）600ms 往往不够，窗口结束后才恢复模糊=恢复那一刻不再抢帧。
//   ③ iframe 通知延后 320ms：原先父页面和每个常驻预渲染 iframe 同一帧各自全站重算（约 3 倍开销），
//      错峰后主页面先切完，iframe 再切。
var _themePauseStyle = null;
function pauseTransitions(){
  if(!_themePauseStyle){
    _themePauseStyle = document.createElement('style');
    _themePauseStyle.textContent = 'html.theme-switching,html.theme-switching *{animation-play-state:paused!important}html.theme-switching *::before,html.theme-switching *::after{animation-play-state:paused!important}' +
      'body.theme-switching .group-box,html.theme-switching .group-box{-webkit-backdrop-filter:none!important;backdrop-filter:none!important}' +
      'body.theme-switching .group-box,html.theme-switching .group-box{transition:background .25s,border-color .25s,box-shadow .25s!important}';
    (document.head || document.documentElement).appendChild(_themePauseStyle);
  }
  var h = document.documentElement, b = document.body;
  h.classList.add('theme-switching');
  if(b) b.classList.add('theme-switching');
  clearTimeout(h._themePauseTimer);
  h._themePauseTimer = setTimeout(function(){
    h.classList.remove('theme-switching');
    if(b) b.classList.remove('theme-switching');
  }, 900);
}

function setDarkMode(dark) {
  pauseTransitions();
  var today = new Date();
  var dateStr = today.getFullYear() + '-' + String(today.getMonth()+1).padStart(2,'0') + '-' + String(today.getDate()).padStart(2,'0');
  try {
    localStorage.setItem('dark_mode', JSON.stringify({date: dateStr, dark: dark}));
  } catch(e) {}
  // 写cookie供服务端is_night_now判断html首帧背景（手动设置当天有效，优先于时间判断，防iframe内导航闪白+子页面跟随）
  try {
    document.cookie = 'dark_mode=' + dateStr + ':' + (dark ? '1' : '0') + '; path=/; max-age=86400';
  } catch(e) {}
  if(dark) document.body.classList.add('dark');
  else document.body.classList.remove('dark');
  // html背景同步：html{background:var(--page-bg)}只能取到:root浅色值(body.dark的--page-bg不冒泡到html)，
  // 必须JS同步documentElement内联背景，否则切黑夜后html底仍是浅灰（滚动露底刺眼）。2026.9.7撤销bgGlow时补回。
  try {
    document.documentElement.style.background = dark ? '#0f172a' : '#f2f5f9';
  } catch(e) {}
  setThemeColor(dark);
  // 同步到所有iframe（预渲染子页面跟着切换）
  // 2026.9.18：延后 320ms 错峰——原先父页面和每个常驻预渲染 iframe 在同一帧各自全站重算(约3倍开销)，
  // 主页面先切完再让 iframe 切，切换瞬间的主线程压力大幅下降。
  clearTimeout(window._themeSyncTimer);
  window._themeSyncTimer = setTimeout(function(){
    try {
      document.querySelectorAll('iframe').forEach(function(f){
        try { f.contentWindow.postMessage({cmd:'themeSync', dark:dark}, '*'); } catch(err){}
      });
    } catch(e) {}
  }, 320);
}

// theme-color动态切换（Android Chrome/微信X5状态栏用；Safari 26+已停用此meta但无害）
function setThemeColor(dark) {
  try {
    var m = document.querySelector('meta[name="theme-color"]');
    if (!m) {
      m = document.createElement('meta');
      m.name = 'theme-color';
      document.head.appendChild(m);
    }
    var _tc = document.documentElement.getAttribute('data-theme-color');
    var _tcd = document.documentElement.getAttribute('data-theme-color-dark');
    m.setAttribute('content', dark ? (_tcd || '#0f172a') : (_tc || '#f2f5f9'));
  } catch(e) {}
}

// iframe内：跟随父页面主题（初始+实时切换）
(function(){
  var inFrame = false;
  try { inFrame = window.self !== window.top; } catch(e) {}
  if (!inFrame) return;
  // 初始跟随父页面（2026.8.6修复：脚本在head执行时iframe自身body未创建会报错→跟随失败，
  // 导致子页面被内联脚本的localStorage/时间逻辑覆盖（晚上强制夜间）。等DOMContentLoaded再同步）
  function syncFromParent(){
    try {
      var pd = window.top.document.body.classList.contains('dark');
      // ⚠️ 2026.9.18 修正：这里**不能**调 pauseTransitions()。
      // pauseTransitions() 是"主题切换"专用的 900ms 全站暂停窗口（animation-play-state:paused!important），
      // 而初始跟随发生在子页面刚加载时——预渲染 iframe 在父页翻转(0.82s)后才显示，
      // 此时窗口往往还没过，父页 replayIn() 刚重启的 hero/入场动画会被按住不播，
      // 表现就是业务方报的"进子页面后要等一会 hero 动画才开始播"（多个子页面都中）。
      // 初始跟随只改主题，不碰动画；真正切主题走下面的 message 分支。
      if (pd) document.body.classList.add('dark');
      else document.body.classList.remove('dark');
      document.documentElement.style.background = pd ? '#0f172a' : '#f2f5f9';
    } catch(e) {}
  }
  if (document.body) syncFromParent();
  else document.addEventListener('DOMContentLoaded', syncFromParent);
  // 接收父页面切换通知
  window.addEventListener('message', function(e){
    if (!e.data || e.data.cmd !== 'themeSync') return;
    pauseTransitions();
    if (e.data.dark) document.body.classList.add('dark');
    else document.body.classList.remove('dark');
    try {
      document.documentElement.style.background = e.data.dark ? '#0f172a' : '#f2f5f9';
    } catch(err) {}
  });
})();

// 2026.8.5状态栏同步：页面加载时按当前主题初始化theme-color（仅顶层页面影响状态栏，iframe内跳过）
(function(){
  if (window.self !== window.top) return;
  try {
    document.addEventListener('DOMContentLoaded', function(){
      setThemeColor(document.body.classList.contains('dark'));
    });
  } catch(e) {}
})();

// 修复后退缓存导致图标不渲染（微信浏览器特定问题）
(function(){
  window.addEventListener('pageshow', function(e){
    if(e.persisted) location.reload();
  });
})();

// iframe内模式：tab栏"首页"→回主页（父窗口秒切）；"我的"→父窗口显示预渲染的我的页
(function(){
  if (window.self === window.top) return;
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('.tab-bar a') : null;
    if (!a) return;
    var href = a.getAttribute('href');
    if (href === '/' || href === '/my') {
      e.preventDefault();
      e.stopPropagation();
      try {
        window.top.postMessage({cmd: href === '/' ? 'hideAll' : 'showMy'}, '*');
      } catch(err) {}
    }
  });
})();

// iframe内模式：父窗口通知重播入场动画（页面预渲染后，显示这一刻重新播动画）
(function(){
  if (window.self === window.top) return;
  window.addEventListener('message', function(e){
    if (!e.data || e.data.cmd !== 'replayAnim') return;
    var els = document.querySelectorAll('.card, .stat-item, .quick-item, .notice-bar, .group-box, .month-group, .bday-card, .sug-card');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var anim = getComputedStyle(el).animationName;
      if (anim && anim !== 'none') {
        el.style.animation = 'none';
        void el.offsetWidth;
        el.style.animation = '';
      }
    }
  });
})();

// 手指按下tab栏即预取目标页（首页/我的跳转秒开）
document.addEventListener('touchstart', function(e){
  var a = e.target && e.target.closest ? e.target.closest('.tab-bar a') : null;
  if (!a || a.classList.contains('active')) return;
  var href = a.getAttribute('href');
  if (href && href !== '#') {
    var l = document.createElement('link');
    l.rel = 'prefetch';
    l.href = href;
    document.head.appendChild(l);
  }
}, {passive: true});



// ===== 蓝屏加载转场（仅登录进小站时显示：登录页提交 + 登录跳转后的首页） =====
(function(){
  // 注入转场层（默认隐藏）
  var loader = document.createElement('div');
  loader.id = 'pageLoader';
  loader.innerHTML =
    '<div class="pl-glow"></div>' +
    '<div class="pl-logo"><i class="ri-hotel-fill"></i></div>' +
    '<div class="pl-ring"></div>' +
    '<div class="pl-text">职工服务小站</div>' +
    '<div class="pl-sub">示例单位</div>';
  var css = document.createElement('style');
  css.textContent = '' +
  '#pageLoader{position:fixed;inset:0;z-index:99999;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;' +
  'background:linear-gradient(135deg,#1e3a8a 0%,#2563eb 45%,#3b82f6 75%,#60a5fa 100%);' +
  'opacity:0;visibility:hidden;transition:opacity .25s ease,visibility .25s}' +
  '#pageLoader.show{opacity:1;visibility:visible}' +
  '#pageLoader.done{opacity:0;visibility:hidden}' +
  '#pageLoader .pl-glow{position:absolute;width:280px;height:280px;border-radius:50%;pointer-events:none;' +
  'background:radial-gradient(circle,rgba(255,255,255,0.18) 0%,transparent 70%);top:50%;left:50%;transform:translate(-50%,-50%);animation:plBreath 2.5s ease-in-out infinite}' +
  '#pageLoader .pl-logo{width:64px;height:64px;border-radius:18px;background:rgba(255,255,255,0.14);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);' +
  'display:flex;align-items:center;justify-content:center;font-size:30px;color:#fff;border:1.5px solid rgba(255,255,255,0.3);' +
  'box-shadow:0 8px 30px rgba(0,0,0,0.22),inset 0 1px 0 rgba(255,255,255,0.3);animation:plPop .4s cubic-bezier(.34,1.56,.64,1)}' +
  '#pageLoader .pl-ring{width:42px;height:42px;border:3px solid rgba(255,255,255,0.22);border-top-color:#fff;border-radius:50%;animation:plSpin .8s linear infinite}' +
  '#pageLoader .pl-text{font-size:15px;font-weight:600;color:rgba(255,255,255,0.95);letter-spacing:3px;text-shadow:0 2px 10px rgba(0,0,0,0.15)}' +
  '#pageLoader .pl-sub{font-size:11px;color:rgba(255,255,255,0.6);letter-spacing:1px}' +
  '@keyframes plPop{from{transform:scale(0.5);opacity:0}to{transform:scale(1);opacity:1}}' +
  '@keyframes plSpin{to{transform:rotate(360deg)}}' +
  '@keyframes plBreath{0%,100%{opacity:0.5;transform:translate(-50%,-50%) scale(1)}50%{opacity:1;transform:translate(-50%,-50%) scale(1.15)}}';
  (document.head || document.documentElement).appendChild(css);
  document.documentElement.appendChild(loader);

  window.showPageLoader = function(){
    loader.classList.remove('done');
    loader.classList.add('show');
  };
  window.hidePageLoader = function(){
    loader.classList.add('done');
    setTimeout(function(){ loader.classList.remove('show'); loader.classList.remove('done'); }, 300);
  };

  // 场景1：登录页提交 → 显示蓝屏 → 350ms后真正提交（转场层跨页面连续）
  var form = document.getElementById('loginForm');
  if (form) {
    form.addEventListener('submit', function(e){
      if (form.dataset.submitting) return;
      e.preventDefault();
      form.dataset.submitting = '1';
      try { document.cookie = 'fromLogin=1; path=/'; } catch(err) {}
      window.showPageLoader();
      setTimeout(function(){ form.submit(); }, 350);
    });
  }

  // 场景2：登录跳转后的首页（带fromLogin标记）→ 显示蓝屏直到就绪；登录页本身不触发
  var fromLogin = false;
  try { fromLogin = document.cookie.indexOf('fromLogin=1') !== -1; } catch(err) {}
  if (fromLogin && !document.getElementById('loginForm')) {
    try { document.cookie = 'fromLogin=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT'; } catch(err) {}
    window.showPageLoader();
    var done = false;
    function hideNow(){ if (!done) { done = true; window.hidePageLoader(); } }
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      setTimeout(hideNow, 500);
    } else {
      document.addEventListener('DOMContentLoaded', function(){ setTimeout(hideNow, 500); });
      setTimeout(hideNow, 1600);
    }
  }
})();
