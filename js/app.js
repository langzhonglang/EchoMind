/* ============================================================
 *  app.js — 页面逻辑：UI 渲染 + 与 AI 引擎 / 播放器对接
 * ============================================================ */
(function () {
  'use strict';

  const $  = function (s) { return document.querySelector(s); };
  const $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  const clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };

  /* ---------------- 全局状态 ---------------- */
  const state = {
    moods: new Set(),
    scenes: new Set(),
    genres: new Set(),
    lang: 'any',
    energy: 50,
    count: 8,
    playlist: [],
    busy: false
  };

  /* ---------------- 工具 ---------------- */
  function fmtTime(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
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
          $('#statusText').textContent = '引擎就绪';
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
  function generate() {
    if (state.busy) return;
    state.busy = true;
    $('#generate').disabled = true;

    // 1) 解析画像
    const profile = AIEngine.parsePrompt($('#prompt').value, {
      moods:  Array.from(state.moods),
      scenes: Array.from(state.scenes),
      genres: Array.from(state.genres),
      lang:   state.lang,
      energy: state.energy
    });

    // 2) 走一遍「推理动画」再出结果
    runThinking(function () {
      const list = AIEngine.recommend(profile, window.SONGS, state.count, 0);
      state.playlist = list;

      renderList(list);
      $('#insight').innerHTML = AIEngine.buildInsight(profile, list);
      player.load(list, 0, true);

      state.busy = false;
      $('#generate').disabled = false;
      $('#statusText').textContent = '已生成 ' + list.length + ' 首';
    });
  }

  /* ============================================================
   *  六、事件绑定
   * ============================================================ */
  function bindEvents() {
    // 生成
    $('#generate').addEventListener('click', function () { generate(); });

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
   *  七、启动
   * ============================================================ */
  function init() {
    buildChips($('#moodChips'),  AIEngine.MOODS,  'moods');
    buildChips($('#sceneChips'), AIEngine.SCENES, 'scenes');
    buildChips($('#genreChips'), AIEngine.GENRES, 'genres');
    buildPresets();
    bindEvents();

    // 首屏自动生成一次，打开就能看到效果
    setTimeout(function () { generate(); }, 420);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
