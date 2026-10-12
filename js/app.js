/* ============================================================
 *  app.js — 页面逻辑：UI 渲染 + 与 AI 引擎 / 播放器对接
 *
 *  v1.1.0 修订要点：
 *    · 补全业务闭环：歌单导出、换一批、随机播放、循环模式
 *    · 新增日志：控制台输出并缓存在 window.__echoMindLogs
 *    · 新增异常处理：空输入拦截、曲库缺失/为空/格式错误/重复 id
 * ============================================================ */
(function () {
  'use strict';

  const $  = function (s) { return document.querySelector(s); };
  const $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  const clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };

  /* ============================================================
   *  零、日志
   *  位置：浏览器控制台（F12）+ window.__echoMindLogs 数组
   * ============================================================ */
  const LOG_TAG = '[EchoMind]';
  const logBuffer = [];

  function log(level, msg, data) {
    const time = new Date().toTimeString().slice(0, 8);
    let line = time + ' [' + level + '] ' + msg;
    if (data !== undefined) {
      try { line += ' ' + JSON.stringify(data); } catch (e) { line += ' [unserializable]'; }
    }
    logBuffer.push(line);
    if (logBuffer.length > 200) logBuffer.shift();

    const payload = data === undefined ? '' : data;
    if (level === 'ERROR') console.error(LOG_TAG, msg, payload);
    else if (level === 'WARN') console.warn(LOG_TAG, msg, payload);
    else console.log(LOG_TAG, msg, payload);
  }

  window.__echoMindLogs = logBuffer;   // 控制台执行 __echoMindLogs 可回看全部日志

  /* ---------------- 全局状态 ---------------- */
  const state = {
    moods: new Set(),
    scenes: new Set(),
    genres: new Set(),
    lang: 'any',
    energy: 50,
    count: 8,
    playlist: [],
    library: [],
    seed: 0,
    busy: false
  };

  /* ---------------- 工具 ---------------- */
  function fmtTime(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  let toastTimer = null;
  function toast(msg) {
    let el = $('#toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'toast';
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2200);
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta);
      resolve();
    });
  }

  /* ============================================================
   *  一、筛选标签
   * ============================================================ */
  function buildChips(container, names, bucket) {
    container.innerHTML = '';
    names.forEach(function (name) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chip';
      btn.textContent = name;
      btn.addEventListener('click', function () {
        if (state[bucket].has(name)) {
          state[bucket].delete(name);
          btn.classList.remove('on');
        } else {
          state[bucket].add(name);
          btn.classList.add('on');
        }
      });
      container.appendChild(btn);
    });
  }

  const PRESETS = [
    { label: '深夜写代码', text: '深夜一个人在写代码，想要安静专注一点的中文歌' },
    { label: '周末咖啡馆', text: '周末下午在咖啡馆看书，想要慵懒治愈的' },
    { label: '跑步燃脂',   text: '跑步健身，要节奏感强、很燃的' },
    { label: '雨天 emo',   text: '下雨天有点emo，想听忧郁的慢歌' },
    { label: '公路旅行',   text: '自驾旅行在路上，想要元气好听的流行歌' },
    { label: '睡前助眠',   text: '准备睡觉了，要很安静的纯音乐' }
  ];

  function buildPresets() {
    const box = $('#presets');
    box.innerHTML = '';
    PRESETS.forEach(function (p) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'preset';
      b.textContent = p.label;
      b.addEventListener('click', function () { $('#prompt').value = p.text; });
      box.appendChild(b);
    });
  }

  /* ============================================================
   *  二、播放器实例
   * ============================================================ */
  const canvas = $('#viz');
  const player = new Player({
    visualizer: { canvas: canvas, ctx: canvas.getContext('2d') },

    onTrack: function (track, index) {
      if (!track) {
        $('#pTitle').textContent = '未选择歌曲';
        $('#pArtist').textContent = '—';
        $('#dur').textContent = '0:00';
        return;
      }
      $('#pTitle').textContent = track.title;
      $('#pArtist').textContent = track.artist + ' · ' + track.genre;
      $('#dur').textContent = fmtTime(track.duration);
      $('#cover').style.setProperty('--c1', track.c1);
      $('#cover').style.setProperty('--c2', track.c2);
      document.title = '▶ ' + track.title + ' - ' + track.artist + ' | EchoMind';
      highlight(index);
    },

    onTime: function (pos, dur) {
      const pct = dur ? (pos / dur) * 100 : 0;
      $('#seekFill').style.width = pct + '%';
      $('#seekKnob').style.left = pct + '%';
      $('#cur').textContent = fmtTime(pos);
    },

    onState: function (s) {
      $('#playBtn').textContent = s.playing ? '⏸' : '▶';
      $('#player').classList.toggle('playing', s.playing);
      $('#shuffle').classList.toggle('on', s.shuffle);
      $('#repeat').classList.toggle('on', s.repeat !== 'off');
      $('#repeat').textContent = s.repeat === 'one' ? '🔂' : '🔁';

      const activeBtn = $('#playlist .track.active .t-play');
      if (activeBtn) activeBtn.textContent = s.playing ? '⏸' : '▶';
    }
  });

  function highlight(index) {
    $$('#playlist .track').forEach(function (el) {
      const on = Number(el.dataset.index) === index;
      el.classList.toggle('active', on);
      const btn = el.querySelector('.t-play');
      if (btn) btn.textContent = (on && player.playing) ? '⏸' : '▶';
    });
  }

  /* ============================================================
   *  三、歌单渲染
   * ============================================================ */
  function renderList(list) {
    const ul = $('#playlist');
    ul.innerHTML = '';

    // 异常处理：空结果给出空态文案，而不是留一片空白
    if (!list || !list.length) {
      ul.innerHTML = '<li class="empty">没有匹配到歌曲，换个描述试试～</li>';
      return;
    }

    list.forEach(function (t, i) {
      const li = document.createElement('li');
      li.className = 'track';
      li.dataset.index = String(i);
      li.style.animationDelay = (i * 35) + 'ms';

      li.innerHTML =
        '<div class="t-cover" style="--c1:' + t.c1 + ';--c2:' + t.c2 + '"><span>♪</span></div>' +
        '<div class="t-main">' +
          '<div class="t-title"><span class="t-name">' + t.title + '</span>' +
          '<em class="match">' + t.match + '%</em></div>' +
          '<div class="t-artist">' + t.artist + ' · ' + t.genre + ' · ' + fmtTime(t.duration) + '</div>' +
          '<div class="t-reason">' + t.reasons.join(' · ') + '</div>' +
        '</div>' +
        '<div class="t-tags">' + t.moods.slice(0, 2).map(function (m) {
          return '<span>' + m + '</span>';
        }).join('') + '</div>' +
        '<button class="t-play" type="button" title="播放">▶</button>';

      li.addEventListener('click', function () { playAt(i); });
      li.querySelector('.t-play').addEventListener('click', function (e) {
        e.stopPropagation();
        playAt(i);
      });

      ul.appendChild(li);
    });
  }

  function playAt(i) {
    if (!state.playlist.length) {
      log('WARN', '歌单为空，忽略播放请求', { index: i });
      toast('歌单为空，无法播放');
      return;
    }
    if (player.index === i) player.toggle();
    else player.load(state.playlist, i, true);
  }

  /* ============================================================
   *  四、AI 思考动画
   * ============================================================ */
  function runThinking(done) {
    const box = $('#thinking');
    const txt = $('#thinkText');
    const bar = $('#thinkBar');
    const steps = AIEngine.THINKING_STEPS;

    box.hidden = false;
    $('#statusText').textContent = 'AI 推理中…';
    bar.style.width = '0%';

    let i = 0;
    (function next() {
      if (i >= steps.length) {
        bar.style.width = '100%';
        setTimeout(function () {
          box.hidden = true;
          done();
        }, 240);
        return;
      }
      const step = steps[i];
      txt.textContent = step.text;
      bar.style.width = Math.round(((i + 1) / steps.length) * 100) + '%';
      i += 1;
      setTimeout(next, step.ms);
    })();
  }

  /* ============================================================
   *  五、生成歌单
   * ============================================================ */
  function hasUserIntent() {
    return $('#prompt').value.trim().length > 0 ||
           state.moods.size > 0 || state.scenes.size > 0 || state.genres.size > 0;
  }

  function generate(isRegenerate) {
    if (state.busy) return;

    // 异常处理①：没有任何输入时不静默生成一堆无关歌曲，给出明确提示
    if (!isRegenerate && !hasUserIntent()) {
      log('WARN', '空输入：用户未提供描述且未选择任何标签，已阻止生成');
      toast('请先描述你的心情，或至少选择一个标签');
      return;
    }

    state.busy = true;
    $('#generate').disabled = true;

    const rawText = $('#prompt').value;
    const profile = AIEngine.parsePrompt(rawText, {
      moods:  Array.from(state.moods),
      scenes: Array.from(state.scenes),
      genres: Array.from(state.genres),
      lang:   state.lang,
      energy: state.energy
    });

    // 「换一批」：给能量目标加一点随机扰动，结果就会不同
    state.seed = isRegenerate ? Math.random() * 9999 : 0;
    if (isRegenerate) {
      profile.energy = clamp(profile.energy + (Math.random() * 24 - 12), 0, 100);
    }

    log('INFO', isRegenerate ? '换一批：重新生成' : '开始生成歌单', {
      prompt: rawText.slice(0, 40),
      moods: profile.moods, scenes: profile.scenes, genres: profile.genres,
      lang: profile.lang, energy: Math.round(profile.energy), count: state.count
    });

    runThinking(function () {
      let list = [];
      try {
        list = AIEngine.recommend(profile, state.library, state.count, state.seed);
      } catch (err) {
        // 异常处理②：推荐引擎抛错时降级为空歌单并提示，不让页面白屏
        log('ERROR', '推荐引擎执行失败', { message: String((err && err.message) || err) });
        list = [];
      }

      state.playlist = list;
      renderList(list);
      $('#insight').innerHTML = AIEngine.buildInsight(profile, list);

      if (list.length) {
        player.load(list, 0, true);
        $('#statusText').textContent = '已生成 ' + list.length + ' 首';
        log('INFO', '生成完成', { count: list.length, top: list[0].title, match: list[0].match });
      } else {
        player.load([], 0, false);
        $('#statusText').textContent = '无匹配结果';
        log('WARN', '生成结果为空');
        toast('没有匹配到歌曲，换个描述试试');
      }

      state.busy = false;
      $('#generate').disabled = false;
    });
  }

  /* ============================================================
   *  六、导出
   * ============================================================ */
  function exportList() {
    if (!state.playlist.length) {
      log('WARN', '导出被拒绝：歌单为空');
      toast('还没有歌单可以导出');
      return;
    }
    const lines = state.playlist.map(function (t, i) {
      return (i + 1) + '. ' + t.title + ' - ' + t.artist +
             '  [' + t.match + '%]  ' + t.reasons.slice(0, 2).join(' / ');
    });
    const text = 'EchoMind · AI 个性化歌单\n' +
                 '共 ' + state.playlist.length + ' 首\n' +
                 '------------------------\n' +
                 lines.join('\n');
    copyText(text).then(function () {
      log('INFO', '歌单已导出到剪贴板', { count: state.playlist.length });
      toast('歌单已复制到剪贴板');
    });
  }

  /* ============================================================
   *  七、曲库加载与校验
   * ============================================================ */
  function loadLibrary() {
    const raw = window.SONGS;

    // 异常处理③：数据文件未加载 / 读取失败
    if (!Array.isArray(raw)) {
      log('ERROR', '曲库加载失败：window.SONGS 不是数组', { type: typeof raw });
      return { ok: false, reason: '曲库文件 js/data.js 未加载或格式错误，请检查后刷新页面。' };
    }
    if (raw.length === 0) {
      log('ERROR', '曲库加载失败：数据为空数组');
      return { ok: false, reason: '曲库为空，没有可用于推荐的歌曲数据。' };
    }

    // 异常处理④：字段缺失 / 类型错误的记录直接跳过
    const valid = raw.filter(function (s) {
      return s &&
             typeof s.id === 'string' && s.id &&
             typeof s.title === 'string' && s.title &&
             typeof s.artist === 'string' &&
             typeof s.energy === 'number' &&
             typeof s.duration === 'number' && s.duration > 0 &&
             Array.isArray(s.moods) && Array.isArray(s.scenes);
    });
    const skipped = raw.length - valid.length;
    if (skipped > 0) {
      log('WARN', '跳过字段不完整的歌曲记录', { skipped: skipped, total: raw.length });
    }

    // 异常处理⑤：重复 id 去重，保留首次出现的记录
    const seen = Object.create(null);
    const deduped = valid.filter(function (s) {
      if (seen[s.id]) {
        log('WARN', '忽略重复歌曲 id', { id: s.id, title: s.title });
        return false;
      }
      seen[s.id] = true;
      return true;
    });
    const removed = valid.length - deduped.length;
    if (removed > 0) log('WARN', '曲库去重完成', { removed: removed });

    if (deduped.length === 0) {
      log('ERROR', '曲库中没有任何合法记录');
      return { ok: false, reason: '曲库中没有合法记录（字段缺失或格式错误）。' };
    }

    log('INFO', '曲库加载完成', {
      total: raw.length, usable: deduped.length, skipped: skipped, deduped: removed
    });
    return { ok: true, list: deduped };
  }

  /* ============================================================
   *  八、事件绑定
   * ============================================================ */
  function bindEvents() {
    // 生成 / 换一批 / 导出
    $('#generate').addEventListener('click', function () { generate(false); });
    $('#shuffleBtn').addEventListener('click', function () { generate(true); });
    $('#exportBtn').addEventListener('click', exportList);

    // 滑杆
    $('#energy').addEventListener('input', function (e) {
      state.energy = Number(e.target.value);
      $('#energyVal').textContent = state.energy;
    });
    $('#count').addEventListener('input', function (e) {
      state.count = Number(e.target.value);
      $('#countVal').textContent = state.count;
    });

    // 语种
    $('#lang').addEventListener('change', function (e) {
      state.lang = e.target.value;
    });

    // 播放器按钮
    $('#playBtn').addEventListener('click', function () { player.toggle(); });
    $('#prev').addEventListener('click', function () { player.prev(); });
    $('#next').addEventListener('click', function () { player.next(false); });
    $('#shuffle').addEventListener('click', function () { player.toggleShuffle(); });
    $('#repeat').addEventListener('click', function () { player.cycleRepeat(); });
    $('#volume').addEventListener('input', function (e) { player.setVolume(e.target.value / 100); });

    // 进度条拖拽
    const seekBar = $('#seekBar');
    let seeking = false;
    function ratioFromEvent(e) {
      const rect = seekBar.getBoundingClientRect();
      const x = (e.clientX !== undefined ? e.clientX : 0) - rect.left;
      return clamp(x / rect.width, 0, 1);
    }
    seekBar.addEventListener('pointerdown', function (e) {
      seeking = true;
      if (seekBar.setPointerCapture) seekBar.setPointerCapture(e.pointerId);
      player.seekRatio(ratioFromEvent(e));
    });
    seekBar.addEventListener('pointermove', function (e) {
      if (seeking) player.seekRatio(ratioFromEvent(e));
    });
    seekBar.addEventListener('pointerup', function () { seeking = false; });
    seekBar.addEventListener('pointercancel', function () { seeking = false; });

    // 快捷键：空格播放/暂停，← → 切歌
    document.addEventListener('keydown', function (e) {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input' || tag === 'select') return;

      if (e.code === 'Space') { e.preventDefault(); player.toggle(); }
      else if (e.code === 'ArrowRight') { player.next(false); }
      else if (e.code === 'ArrowLeft') { player.prev(); }
    });
  }

  /* ============================================================
   *  九、启动
   * ============================================================ */
  function init() {
    log('INFO', '应用启动');

    const lib = loadLibrary();
    if (!lib.ok) {
      // 曲库不可用：把原因显示在页面上，按钮置灰，避免白屏或点击无反应
      $('#statusText').textContent = '曲库不可用';
      $('#insight').textContent = lib.reason;
      $('#playlist').innerHTML = '<li class="empty">曲库不可用，无法生成歌单</li>';
      $('#generate').disabled = true;
      toast(lib.reason);
      return;
    }
    state.library = lib.list;

    buildChips($('#moodChips'),  AIEngine.MOODS,  'moods');
    buildChips($('#sceneChips'), AIEngine.SCENES, 'scenes');
    buildChips($('#genreChips'), AIEngine.GENRES, 'genres');
    buildPresets();
    bindEvents();

    $('#statusText').textContent = '曲库就绪 · ' + state.library.length + ' 首';

    // 首屏自动生成一次，打开就能看到效果
    setTimeout(function () { generate(false); }, 420);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
