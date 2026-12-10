(function(){
'use strict';
function install(){
 var w=window,d=document,tab=d.getElementById('rmTab'),wrap=d.getElementById('rmFrameWrap');
 if(!tab||!wrap||d.getElementById('unav'))return;
 var navStyle=d.createElement('style');navStyle.id='station-nav-style';navStyle.textContent="#unav{position:fixed;z-index:200005;left:0;right:0;bottom:0;height:calc(61px + env(safe-area-inset-bottom));padding:0 0 env(safe-area-inset-bottom);box-sizing:border-box;display:flex;justify-content:center;background:#fff;border-top:1px solid #e3eaf3;box-shadow:0 -2px 12px rgba(30,57,91,.045)}#unav button{position:relative;flex:1;max-width:180px;height:60px;border:0;background:transparent;color:#8997a7;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;padding:4px 0 5px;font:500 10.5px -apple-system,BlinkMacSystemFont,\"PingFang SC\",\"Microsoft YaHei\",sans-serif;cursor:pointer;-webkit-tap-highlight-color:transparent}#unav button svg{width:21px;height:21px;stroke:currentColor;stroke-width:1.9;fill:none;stroke-linecap:round;stroke-linejoin:round}#unav button i{font-size:22px;line-height:21px;font-style:normal}#unav button.active{color:#2563eb;font-weight:650}#unav button.active:after{content:\"\";position:absolute;top:0;left:50%;width:21px;margin-left:-10px;height:2px;background:currentColor;border-radius:0 0 3px 3px}#unav button:active{opacity:.7}#unav.dark{background:rgba(10,14,22,.88);-webkit-backdrop-filter:blur(24px) saturate(180%);backdrop-filter:blur(24px) saturate(180%);border-top-color:#26364c;box-shadow:0 -2px 12px rgba(0,0,0,.5)}#unav.dark button{color:#8c9bad}#unav.dark button.active{color:#72a8ff}";d.head.appendChild(navStyle);
 var holder=d.createElement('div');holder.innerHTML="<nav id=\"unav\" aria-label=\"小站导航\"><button type=\"button\" data-page=\"home\" class=\"active\"><svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M3 10.5 12 3l9 7.5\"/><path d=\"M5.5 9.5V20h13V9.5M10 20v-6h4v6\"/></svg><span>首页</span></button><button type=\"button\" data-page=\"reports\"><svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M4 20h16M6 17v-5h3v5M11 17V7h3v10M16 17V4h3v13\"/></svg><span>报表</span></button><button type=\"button\" data-page=\"yuqing\"><svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z\"/><circle cx=\"12\" cy=\"12\" r=\"2.8\"/></svg><span>舆情</span></button><button type=\"button\" data-page=\"my\"><svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><circle cx=\"12\" cy=\"8\" r=\"3.5\"/><path d=\"M5 20c.3-4 2.8-6.3 7-6.3s6.7 2.3 7 6.3\"/></svg><span>我的</span></button></nav>";var bar=holder.firstChild;d.body.appendChild(bar);
 try {
      var style=d.createElement('style');
      style.textContent="#rmFrameWrap{transform-origin:50% 100%;transform:translate3d(0,10%,0) scale(.93)!important;opacity:0;transition:transform .45s cubic-bezier(.22,1,.36,1),opacity .25s ease!important;will-change:transform,opacity}#rmFrameWrap.vis{transform:translate3d(0,0,0) scale(1)!important;opacity:1}#previewLight{position:fixed;top:0;left:0;right:0;bottom:0;z-index:100010;pointer-events:none;overflow:hidden;opacity:0}#previewLight.sweep{animation:lightOpacity .52s ease-out both}#previewLight:after{content:'';position:absolute;top:0;bottom:0;left:-80%;width:65%;transform:skewX(-18deg) translate3d(0,0,0);background:linear-gradient(90deg,rgba(255,255,255,0),rgba(255,255,255,.06) 25%,rgba(255,255,255,.48) 50%,rgba(255,255,255,.06) 75%,rgba(255,255,255,0))}#previewLight.sweep:after{animation:lightPass .52s cubic-bezier(.25,.46,.45,.94) both}@keyframes lightOpacity{0%{opacity:0}20%{opacity:.8}80%{opacity:.45}100%{opacity:0}}@keyframes lightPass{from{transform:skewX(-18deg) translate3d(0,0,0)}to{transform:skewX(-18deg) translate3d(320vw,0,0)}}@media(prefers-reduced-motion:reduce){#rmFrameWrap{transition:none!important}#previewLight.sweep,#previewLight.sweep:after{animation:none!important}}";
      d.head.appendChild(style);
      var light=d.createElement('div');light.id='previewLight';d.body.appendChild(light);
      function sweep(){light.className='';void light.offsetWidth;light.className='sweep';}
      tab.addEventListener('click',sweep,false);
      w.addEventListener('message',function(e){if(e.origin===location.origin&&e.source===d.getElementById('rmFrame').contentWindow&&e.data&&e.data.type==='rm:home')sweep();},false);
      // Preview-only: keep the real reports list alive and prepare the weekly detail once.
      var weekLayer=d.createElement('iframe');weekLayer.id='weeklyPreviewFrame';weekLayer.title='各科每周工作情况';weekLayer.setAttribute('aria-hidden','true');
      var weekStyle=d.createElement('style');
      weekStyle.textContent='#rmFrameWrap #rmFrame{transition:transform .4s cubic-bezier(.22,1,.36,1),opacity .4s ease;transform-origin:50% 50%}#rmFrameWrap.weekly-open #rmFrame{transform:scale(.975);opacity:.86}#weeklyPreviewFrame{position:absolute;z-index:3;top:0;right:0;bottom:0;left:0;width:100%;height:100%;border:0;background:#f6f6f4;visibility:hidden;pointer-events:none;opacity:0;transform:translate3d(0,22px,0) scale(.985);transition:transform .4s cubic-bezier(.22,1,.36,1),opacity .25s ease,visibility 0s linear .4s}#rmFrameWrap.weekly-open #weeklyPreviewFrame{visibility:visible;opacity:1;transform:translate3d(0,0,0) scale(1);transition:transform .4s cubic-bezier(.22,1,.36,1),opacity .28s ease,visibility 0s} @media(prefers-reduced-motion:reduce){#weeklyPreviewFrame,#rmFrameWrap #rmFrame{transition:none!important}}';d.head.appendChild(weekStyle);wrap.appendChild(weekLayer);
      var weekReady=false,weekWanted=false,weekTimer=null,weekLink=null,weekLoadedAt=0,loadedPath='',weekCard=null;
      function injectSweepCss(doc){try{if(!doc||!doc.head||doc.getElementById('rmSweepStyle'))return;var st=doc.createElement('style');st.id='rmSweepStyle';st.textContent='.card.rm-sweep{position:relative}.card.rm-sweep::after{content:\'\';position:absolute;top:0;right:0;bottom:0;left:0;pointer-events:none;z-index:9;border-radius:inherit;background-image:linear-gradient(105deg,rgba(23,23,23,0) 34%,rgba(23,23,23,.13) 48%,rgba(23,23,23,.20) 52%,rgba(23,23,23,.13) 56%,rgba(23,23,23,0) 70%);background-size:300% 100%;background-repeat:no-repeat;animation:rmSweepRun .85s cubic-bezier(.25,.46,.45,.94) infinite}@keyframes rmSweepRun{from{background-position:200% 0}to{background-position:-100% 0}}';doc.head.appendChild(st);}catch(ex){}}
      function sweepCard(card){try{if(!card||!card.classList)return;card.classList.remove('rm-sweep');void card.offsetWidth;card.classList.add('rm-sweep');}catch(ex){}}
      function findCard(el,doc){try{var n=el;while(n&&n!==doc.body){var cn=' '+(n.className||'')+' ';if(cn.indexOf(' card ')>-1)return n;n=n.parentNode;}}catch(ex){}return null;}
      function hideWeek(){try{if(weekCard&&weekCard.classList)weekCard.classList.remove('rm-sweep');}catch(e1){}weekWanted=false;if(weekTimer){clearTimeout(weekTimer);weekTimer=null;}if(weekLink){weekLink.removeAttribute('aria-busy');var go=weekLink.querySelector('.go');if(go&&go.getAttribute('data-old')){go.innerHTML=go.getAttribute('data-old');go.removeAttribute('data-old');}}wrap.classList.remove('weekly-open');weekLayer.style.pointerEvents='none';try{setTimeout(function(){if(!wrap.classList.contains('weekly-open')){weekLayer.style.visibility='hidden';}},420);}catch(eH){}weekLayer.setAttribute('aria-hidden','true');}
      w.addEventListener('popstate',function(){try{if(weekWanted||wrap.classList.contains('weekly-open'))hideWeek();}catch(exP){}try{if(w.hxDepthOf&&w.hxDepthOf()>2&&w.hxSetDepth)w.hxSetDepth(2);}catch(exQ){}},false);
      function showWeek(){try{if(weekCard&&weekCard.classList)weekCard.classList.remove('rm-sweep');}catch(e0){}if(!weekWanted||!weekReady)return;/* 2026.11.5：详情层还是空白页（about:blank / 加载失败）就别盖上去，否则用户看到一整片空白 */try{var _wl=weekLayer.contentWindow;if(!_wl||!_wl.location||!_wl.location.href||_wl.location.href==='about:blank')return;}catch(exBlank){return;}/* 2026.11.5：加载途中用户已经右滑退回，就别再把子页弹出来 */try{if(w.hxDepthOf&&w.hxDepthOf()<2){weekWanted=false;if(weekTimer){clearTimeout(weekTimer);weekTimer=null;}return;}}catch(exD){}weekWanted=false;if(weekTimer){clearTimeout(weekTimer);weekTimer=null;}if(weekLink){weekLink.removeAttribute('aria-busy');var go=weekLink.querySelector('.go');if(go&&go.getAttribute('data-old')){go.innerHTML=go.getAttribute('data-old');go.removeAttribute('data-old');}}weekLayer.style.pointerEvents='auto';weekLayer.style.visibility='visible';wrap.classList.add('weekly-open');weekLayer.setAttribute('aria-hidden','false');try{weekLayer.contentWindow.postMessage({type:'rm:sat',top:d.getElementById('__satprobe')?d.getElementById('__satprobe').offsetHeight:0},location.origin);}catch(ex){}}
      weekLayer.addEventListener('load',function(){try{if(weekLayer.contentWindow.location.href==='about:blank'&&(weekWanted||wrap.classList.contains('weekly-open'))){hideWeek();if(w.hxDepthOf&&w.hxDepthOf()>=2)w.history.back();return;}var wd=weekLayer.contentDocument;if(weekLayer.contentWindow.location.pathname!==loadedPath){weekReady=false;return;}var detailStyle=wd.createElement('style');detailStyle.textContent='.wrap>*,.top-in,.top:after{animation:none!important}';wd.head.appendChild(detailStyle);wd.addEventListener('click',function(e){var a=e.target;while(a&&a!==wd.body){if(a.tagName==='A'&&a.getAttribute('href')==='/reports'){e.preventDefault();e.stopImmediatePropagation();try{if(w.hxDepthOf&&w.hxDepthOf()>=2){w.history.back();}else{hideWeek();}}catch(xb){hideWeek();}return;}a=a.parentNode;}},true);weekReady=true;weekLoadedAt=Date.now();showWeek();}catch(ex){weekReady=false;}},false);
      function setupWeekly(doc){try{if(!doc||!doc.location||doc.location.pathname!=='/reports'||doc.__weeklyBound)return;if(!doc.querySelector('a[href^="/reports/"]'))return;doc.__weeklyBound=true;injectSweepCss(doc);doc.addEventListener('click',function(e){var el=e.target;while(el&&el!==doc.body){if(el.tagName==='A'&&(el.getAttribute('href')||'').indexOf('/reports/')===0){e.preventDefault();e.stopImmediatePropagation();try{if(w.hxPush)w.hxPush(2);}catch(exP){}var target=(el.getAttribute('href')||'');weekWanted=true;weekLink=el;el.setAttribute('aria-busy','true');weekCard=findCard(el,doc);try{sweepCard(weekCard);}catch(exS){}weekReady=false;loadedPath=target;try{var _uw=weekLayer.contentWindow,_satk=(function(){try{var p=d.getElementById('__satprobe');return p?Math.round(p.offsetHeight):0;}catch(e){return 0;}})(),_u=target+'?_station_refresh='+Date.now()+(_satk?'&sat='+_satk:'');if(_uw&&_uw.location){_uw.location.replace(_u);}else{weekLayer.src=_u;}}catch(ex4){try{weekLayer.src=target+'?_station_refresh='+Date.now()+(typeof _satk!=='undefined'&&_satk?'&sat='+_satk:'');}catch(ex5){}}var go=el.querySelector('.go');if(go&&!go.getAttribute('data-old')){go.setAttribute('data-old',go.innerHTML);go.textContent='正在打开…';}if(weekTimer)clearTimeout(weekTimer);weekTimer=setTimeout(function(){if(weekWanted){weekWanted=false;el.removeAttribute('aria-busy');try{if(weekCard&&weekCard.classList)weekCard.classList.remove('rm-sweep');}catch(e3){}/* 2026.11.5：超时降级前必须先把覆盖层收掉，否则 weekly-open 残留、浮层停在空白页 = 业务方说的白屏 */hideWeek();doc.location.href=target;try{if(w.hxDepthOf&&w.hxDepthOf()>=2){w.history.replaceState({hxD:1},'',w.location.pathname);if(w.hxSetDepth)w.hxSetDepth(1);}}catch(xc){}}},6000);return;}el=el.parentNode;}},true);}catch(ex){}}
      var reportFrame=d.getElementById('rmFrame');reportFrame.addEventListener('load',function(){try{setupWeekly(reportFrame.contentDocument);}catch(ex){}},false);try{setupWeekly(reportFrame.contentDocument);}catch(ex){}
      var buttons=document.querySelectorAll('#unav button');
      var mid=buttons[1],defaultMid=mid.innerHTML,nav=document.getElementById('unav'),pf=d.getElementById('pageFrame');
      function setActive(which){var isCurrent=which==='current',tone=which==='reports'?'#171717':'#2563eb';if(isCurrent){try{var pd=pf.contentDocument,active=pd.querySelector('.tab-bar a.active,.tabbar a.active,.tabbar a.on'),label=active&&active.querySelector('span'),icon=active&&active.querySelector('i'),meta=pd.querySelector('meta[name=theme-color]'),name=label?label.textContent.trim():(pd.title||'功能').split(/[-·|]/)[0].trim();if(!name||name.length>8)name='功能';mid.innerHTML='';if(icon){var ic=d.createElement('i');ic.className=icon.className;mid.appendChild(ic);}else{var ic=d.createElement('i');ic.className='ri-apps-line';mid.appendChild(ic);}var span=document.createElement('span');span.textContent=name;mid.appendChild(span);if(meta&&/^#[0-9a-f]{3,8}$/i.test(meta.content))tone=meta.content;}catch(ex){}mid.setAttribute('data-page','current');}else{if(mid.getAttribute('data-page')==='current')mid.innerHTML=defaultMid;mid.setAttribute('data-page','reports');}var activeDoc=isCurrent&&pf?pf.contentDocument:d;var _dk=(d.body&&d.body.classList.contains('dark'))||false;try{if(activeDoc&&activeDoc.body&&activeDoc.body.classList.contains('dark'))_dk=true;}catch(ex){}nav.className=_dk?'dark':'';for(var i=0;i<buttons.length;i++){var on=buttons[i].getAttribute('data-page')===which;buttons[i].className=on?'active':'';buttons[i].style.color=on?tone:'';if(on)buttons[i].setAttribute('aria-current','page');else buttons[i].removeAttribute('aria-current');}}
      function suppress(doc){try{if(!doc||!doc.head||doc.getElementById('previewUnifiedStyle'))return;var st=doc.createElement('style');st.id='previewUnifiedStyle';st.textContent='.station-nav-replaced{visibility:hidden!important;pointer-events:none!important}';var bars=doc.querySelectorAll('.tab-bar,.tabbar,.bottom-nav,.bottom-bar');for(var b=0;b<bars.length;b++){if(bars[b].querySelector('a[href="/"]')&&bars[b].querySelector('a[href="/my"]'))bars[b].classList.add('station-nav-replaced');}try{var space=parseFloat(doc.defaultView.getComputedStyle(doc.body).paddingBottom)||0;if(space<90)doc.body.style.paddingBottom='calc(90px + env(safe-area-inset-bottom))';}catch(ex){};doc.head.appendChild(st);var fs=doc.getElementsByTagName('iframe');for(var i=0;i<fs.length;i++)watch(fs[i]);}catch(ex){}}
      function watch(f){if(f.__unifiedBound)return;f.__unifiedBound=true;f.addEventListener('load',function(){try{suppress(f.contentDocument);if(f.id==='pageFrame'&&f.classList.contains('show'))setActive('current');}catch(ex){}},false);try{suppress(f.contentDocument);}catch(ex){}}
      suppress(d);
      var frames=d.getElementsByTagName('iframe');for(var k=0;k<frames.length;k++)watch(frames[k]);
  /* ===== 2026.11.11 舆情壳：与报表壳同一机制（常驻 iframe + 空闲预取 + 推入动画）
     原来点舆情走 location.href='/yuqing'，整页重新加载 → 用户感觉"一点就不动了"。===== */
  var yqWrap=null,yqFr=null,yqStarted=false,yqHideT=null;
  function yqSat(){try{var p=d.getElementById('__satprobe');return p?p.offsetHeight:0;}catch(e){return 0;}}
  function yqWarm(){
    if(yqStarted||!yqFr)return; yqStarted=true;
    yqFr.src='/yuqing?sat='+yqSat();
    var ld=d.getElementById('yqLoading'),hid=false;
    var t0=setTimeout(function(){if(ld&&!hid){hid=true;ld.classList.add('hide');}},5000);
    yqFr.addEventListener('load',function(){
      hid=true;try{clearTimeout(t0);}catch(e0){}
      var l=d.getElementById('yqLoading');if(l)l.classList.add('hide');
      try{watch(yqFr);}catch(e1){}
      try{if(yqFr.contentWindow)yqFr.contentWindow.postMessage({type:'rm:sat',top:yqSat()},location.origin);}catch(e2){}
    },false);
  }
  function openYq(){
    sweep();
    yqWarm();
    if(!yqWrap)return;
    if(yqHideT){clearTimeout(yqHideT);yqHideT=null;}
    if(!yqWrap.classList.contains('on')){yqWrap.classList.add('on');void yqWrap.offsetWidth;}
    yqWrap.classList.add('vis');
    if(window.hxPush&&(!window.hxDepthOf||window.hxDepthOf()<1)){try{window.hxPush(1);}catch(eh){}}
    setActive('yuqing');
  }
  function closeYq(){
    if(!yqWrap||!yqWrap.classList.contains('vis'))return;
    yqWrap.classList.remove('vis');
    yqHideT=setTimeout(function(){if(yqWrap)yqWrap.classList.remove('on');},460);
  }
  (function buildYqShell(){
    try{
      if(!wrap)return;
      var st=d.createElement('style');st.id='station-yq-style';
      st.textContent='#yqFrameWrap{position:fixed;inset:0;z-index:100000;background:#F1F4F8;transform-origin:50% 100%;transform:translate3d(0,10%,0) scale(.93);border-radius:26px;overflow:hidden;transition:transform .45s cubic-bezier(.22,1,.36,1),opacity .25s ease;will-change:transform,opacity;visibility:hidden;opacity:0}#yqFrameWrap.on{visibility:visible}#yqFrameWrap.vis{transform:translate3d(0,0,0) scale(1);border-radius:0;opacity:1}#yqFrame{width:100%;height:100%;border:0;display:block;background:#F1F4F8}#yqLoading{position:absolute;inset:0;z-index:2;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:15px;background:#F1F4F8;transition:opacity .28s ease}#yqLoading.hide{opacity:0;pointer-events:none}#yqLoading span{width:21px;height:21px;border:2px solid #dbe3ec;border-top-color:#2563eb;border-radius:50%;animation:yqSpin .72s linear infinite}#yqLoading em{font-style:normal;font-size:11.5px;letter-spacing:.16em;color:#9aa7b6}@keyframes yqSpin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){#yqFrameWrap{transition:none!important}}';
      d.head.appendChild(st);
      var h=d.createElement('div');
      h.innerHTML='<div id="yqFrameWrap"><iframe id="yqFrame" src="about:blank" scrolling="yes"></iframe><div id="yqLoading"><span></span><em>正在打开舆情</em></div></div>';
      d.body.appendChild(h.firstChild);
      yqWrap=d.getElementById('yqFrameWrap');yqFr=d.getElementById('yqFrame');
    }catch(e){}
  })();
  if('requestIdleCallback' in window){requestIdleCallback(yqWarm,{timeout:2200});}else{setTimeout(yqWarm,1200);}

      if(w.MutationObserver){var rw=d.getElementById('rmFrameWrap'),mf=d.getElementById('myFrame');var navObserver=new w.MutationObserver(function(){if(rw&&rw.classList.contains('vis'))setActive('reports');else if(yqWrap&&yqWrap.classList.contains('vis'))setActive('yuqing');else if(mf&&mf.classList.contains('show'))setActive('my');else if(pf&&pf.classList.contains('show'))setActive('current');else setActive('home');});if(rw)navObserver.observe(rw,{attributes:true,attributeFilter:['class']});if(mf)navObserver.observe(mf,{attributes:true,attributeFilter:['class']});if(pf)navObserver.observe(pf,{attributes:true,attributeFilter:['class']});}
      /* 2026.11.4 底栏跟随夜间模式：首页切夜间时只改 body.class，原来没人通知 #unav，导致底栏永远停在亮色。这里盯住 body 的 class，外加主题同步消息，实时跟着变。 */
      try{
        var syncNavDark=function(){
          try{
            if(!nav)nav=d.getElementById('unav');
            if(!nav)return;
            if(d.body&&d.body.classList.contains('dark'))nav.classList.add('dark');
            else nav.classList.remove('dark');
          }catch(e){}
        };
        if(w.MutationObserver&&d.body){new w.MutationObserver(syncNavDark).observe(d.body,{attributes:true,attributeFilter:['class']});}
        w.addEventListener('message',function(e){if(e.data&&(e.data.cmd==='themeSync'||e.data.type==='theme'||e.data.type==='themeSync'))setTimeout(syncNavDark,0);},false);
        d.addEventListener('visibilitychange',syncNavDark,false);
        syncNavDark();
      }catch(exDark){}
      function closeReports(){hideWeek();var rw=d.getElementById('rmFrameWrap');if(rw&&rw.classList.contains('vis'))w.postMessage({type:'rm:home'},location.origin);}
      for(var z=0;z<buttons.length;z++){buttons[z].onclick=function(){var page=this.getAttribute('data-page'),home=d.querySelector('.tab-bar a[href="/"]'),my=d.getElementById('myTab');if(page==='home'){closeYq();closeReports();if(home)home.click();setActive('home');}else if(page==='reports'){var fromYq=!!(yqWrap&&yqWrap.classList.contains('vis'));closeYq();hideWeek();try{if(w.hxDepthOf&&w.hxDepthOf()>1){w.history.go(-(w.hxDepthOf()-1));}}catch(xR){}/* 已在本页时别再走 home.click()，否则会把报表壳关掉再打开、历史也乱 */if(!fromYq&&!wrap.classList.contains('vis')&&home)home.click();if(tab)tab.click();setActive('reports');}else if(page==='yuqing'){hideWeek();try{if(w.hxDepthOf&&w.hxDepthOf()>1){history.replaceState({hxD:1},'',location.pathname);if(w.hxSetDepth)w.hxSetDepth(1);}}catch(exY){}if(wrap.classList.contains('vis')){wrap.classList.remove('vis');setTimeout(function(){if(!wrap.classList.contains('vis'))wrap.classList.remove('on');},460);}if(pf)pf.classList.remove('show');var myFrame=d.getElementById('myFrame');if(myFrame)myFrame.classList.remove('show');openYq();}else if(page==='my'){closeYq();closeReports();if(my)my.click();setActive('my');}};}

 } catch(error){
   try { var hidden=d.querySelectorAll('.station-nav-replaced'); for(var i=0;i<hidden.length;i++)hidden[i].classList.remove('station-nav-replaced'); if(bar.parentNode)bar.parentNode.removeChild(bar); } catch(ignore){}
   if(window.console&&console.warn)console.warn('station navigation fallback',error);
 }
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',install);else install();
})();
