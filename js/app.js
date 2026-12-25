/* ============================================================
 *  app.js — EchoMind 2.0 前端控制层
 *
 *  页面 → /api（Agent / RAG）→ Python 服务 → LLM / 知识库 / 曲库
 *  v2.0 相对 v1.1 的变化：
 *    · 不再在浏览器里跑规则推荐，推荐由服务端 Agent 工具链完成
 *    · 新增知识问答（RAG）与 Agent 运行轨迹
 *    · 新增引用展示、模型/Provider 状态、结构化错误反馈
 * ============================================================ */
(function () {
  'use strict';

  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.prototype.slice.call(document.querySelectorAll(s));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  /* ---------------- 日志 ---------------- */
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
    if (level === 'ERROR') console.error(LOG_TAG, msg, data);
    else if (level === 'WARN') console.warn(LOG_TAG, msg, data);
    else console.log(LOG_TAG, msg, data);
  }
  window.__echoMindLogs = logBuffer;

  const MOODS = ['治愈', '元气', '深夜', '孤独', '怀旧', '浪漫', '专注', '热血', '平静', '忧郁'];
  const SCENES = ['通勤', '学习', '健身', '睡前', '咖啡馆', '雨天', '派对', '旅行', '加班', '独处', '深夜'];
  const GENRES = ['Indie Pop', 'Synthwave', 'Dream Pop', '民谣', 'EDM', 'Lo-fi', 'Post Rock',
    'City Pop', 'Metal', 'Jazz', 'Indie Rock', 'Pop Rock', 'Bedroom Pop', 'Ambient',
    'R&B', 'Future Bass', 'Bossa Nova', 'Synth Pop', 'Folk', 'Techno', 'Ballad', 'Soul'];

  const PRESETS = [
    { label: '深夜写代码', text: '深夜一个人在写代码，想要安静专注一点的中文歌' },
    { label: '周末咖啡馆', text: '周末下午在咖啡馆看书，想要慵懒治愈的' },
    { label: '跑步燃脂', text: '跑步健身，要节奏感强、很燃的' },
    { label: '雨天 emo', text: '下雨天有点emo，想听忧郁的慢歌' },
    { label: '公路旅行', text: '自驾旅行在路上，想要元气好听的流行歌' },
    { label: '睡前助眠', text: '准备睡觉了，要很安静的纯音乐' }
  ];

  const ASK_EXAMPLES = [
    '深夜写代码为什么适合 60–90 BPM 的歌？',
    '健身歌单的 BPM 和能量区间是多少？',
    '为睡前歌单排序时如何兼顾能量递减和歌手多样性？',
    '《晴天》的吉他 solo 用了什么效果器？'
  ];

  const state = {
    moods: new Set(),
    scenes: new Set(),
    genres: new Set(),
    lang: 'any',
    energy: 50,
    energySet: false,
    count: 8,
    playlist: [],
    busy: false,
    lastResult: null,
    lastTrace: [],
    lastMetrics: null,
    health: null
  };

  /* ---------------- 通用工具 ---------------- */
  function fmtTime(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  function withCitations(text) {
    return escapeHtml(text || '').replace(/\[(K[1-9]\d*)\]/g, '<em class="cite">[$1]</em>');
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
    toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise((resolve) => {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); } catch (e) { /* ignore */ }
      document.body.removeChild(ta);
      resolve();
    });
  }

  async function api(path, options) {
    const opts = options || {};
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), opts.timeout || 100000);
    try {
      const res = await fetch(path, {
        method: opts.method || 'GET',
        headers: opts.body ? { 'Content-Type': 'application/json' } : undefined,
        body: opts.body ? JSON.stringify(opts.body) : undefined,
        signal: controller.signal
      });
      let data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok) {
        const msg = data && data.error ? data.error.message : ('HTTP ' + res.status);
        throw new Error(msg);
      }
      if (!data || data.ok === false) {
        throw new Error((data && data.error && data.error.message) || '服务返回失败');
      }
      return data;
    } catch (err) {
      if (err.name === 'AbortError') throw new Error('请求超时，请检查网络或稍后重试');
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  /* ---------------- 标签与预设 ---------------- */
  function buildChips(container, names, bucket) {
    container.innerHTML = '';
    names.forEach((name) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chip';
      btn.textContent = name;
      btn.addEventListener('click', () => {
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

  function buildPresets() {
    const box = $('#presets');
    box.innerHTML = '';
    PRESETS.forEach((p) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'preset';
      b.textContent = p.label;
      b.addEventListener('click', () => {
        $('#prompt').value = p.text;
        $('#prompt').focus();
      });
      box.appendChild(b);
    });
  }

  function buildAskExamples() {
    const box = $('#askExamples');
    box.innerHTML = '';
    ASK_EXAMPLES.forEach((q) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ask-example';
      b.textContent = q;
      b.addEventListener('click', () => {
        $('#question').value = q;
        ask();
      });
      box.appendChild(b);
    });
  }

  /* ---------------- 播放器（辅助） ---------------- */
  const canvas = $('#viz');
  const player = new Player({
    visualizer: { canvas: canvas, ctx: canvas.getContext('2d') },
    onTrack: (track) => {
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
      highlight();
    },
    onTime: (pos, dur) => {
      const pct = dur ? (pos / dur) * 100 : 0;
      $('#seekFill').style.width = pct + '%';
      $('#seekKnob').style.left = pct + '%';
      $('#cur').textContent = fmtTime(pos);
    },
    onState: (s) => {
      $('#playBtn').textContent = s.playing ? '⏸' : '▶';
      $('#player').classList.toggle('playing', s.playing);
      $('#shuffle').classList.toggle('on', s.shuffle);
      $('#repeat').classList.toggle('on', s.repeat !== 'off');
      $('#repeat').textContent = s.repeat === 'one' ? '🔂' : '🔁';
      const activeBtn = $('#playlist .track.active .t-play');
      if (activeBtn) activeBtn.textContent = s.playing ? '⏸' : '▶';
    }
  });

  function highlight() {
    $$('#playlist .track').forEach((el) => {
      const on = Number(el.dataset.index) === player.index;
      el.classList.toggle('active', on);
      const btn = el.querySelector('.t-play');
      if (btn) btn.textContent = (on && player.playing) ? '⏸' : '▶';
    });
  }

  function playAt(i) {
    if (!state.playlist.length) {
      toast('歌单为空，无法播放');
      return;
    }
    if (player.index === i) player.toggle();
    else player.load(state.playlist, i, true);
  }

  /* ---------------- 渲染歌单 ---------------- */
  function renderPlaylist(data) {
    state.playlist = (data.playlist && data.playlist.tracks) || [];
    state.lastResult = data;
    const stats = (data.playlist && data.playlist.stats) || {};

    $('#playlistTitle').textContent = data.title || 'Agent 生成结果';
    const m = data.metrics || {};
    $('#metaLine').textContent = state.playlist.length
      ? `${stats.count} 首 · 平均匹配 ${stats.avg_match}% · ${stats.artists} 位歌手 · ${stats.genres} 种风格 · ${((m.total_ms || 0) / 1000).toFixed(1)}s · ${m.model || m.provider || ''}`
      : '没有生成歌曲';

    $('#insight').innerHTML = withCitations(data.summary || '');
    renderSources(data.citations || []);

    const ul = $('#playlist');
    ul.innerHTML = '';
    if (!state.playlist.length) {
      ul.innerHTML = '<li class="empty">没有匹配到歌曲，换个描述试试～</li>';
      player.load([], 0, false);
      return;
    }

    state.playlist.forEach((t, i) => {
      const li = document.createElement('li');
      li.className = 'track';
      li.dataset.index = String(i);
      li.style.animationDelay = (i * 35) + 'ms';

      const cover = document.createElement('div');
      cover.className = 't-cover';
      cover.style.setProperty('--c1', t.c1);
      cover.style.setProperty('--c2', t.c2);
      cover.innerHTML = '<span>♪</span>';

      const main = document.createElement('div');
      main.className = 't-main';
      const titleRow = document.createElement('div');
      titleRow.className = 't-title';
      const name = document.createElement('span');
      name.className = 't-name';
      name.textContent = t.title;
      const match = document.createElement('em');
      match.className = 'match';
      match.textContent = t.match + '%';
      titleRow.appendChild(name);
      titleRow.appendChild(match);

      const artist = document.createElement('div');
      artist.className = 't-artist';
      artist.textContent = `${t.artist} · ${t.genre} · ${fmtTime(t.duration)} · ${t.energy} 能量 / ${t.tempo} BPM`;

      const reason = document.createElement('div');
      reason.className = 't-reason';
      reason.textContent = (t.reasons || []).join(' · ');

      main.appendChild(titleRow);
      main.appendChild(artist);
      main.appendChild(reason);
      if (t.note) {
        const note = document.createElement('div');
        note.className = 't-note';
        note.innerHTML = '<b>推荐理由</b> ' + escapeHtml(t.note);
        main.appendChild(note);
      }

      const tags = document.createElement('div');
      tags.className = 't-tags';
      Array.from(new Set((t.moods || []).slice(0, 2).concat((t.scenes || []).slice(0, 1)))).forEach((tag) => {
        const span = document.createElement('span');
        span.textContent = tag;
        tags.appendChild(span);
      });

      const play = document.createElement('button');
      play.className = 't-play';
      play.type = 'button';
      play.title = '播放';
      play.textContent = '▶';
      play.addEventListener('click', (e) => {
        e.stopPropagation();
        playAt(i);
      });

      li.appendChild(cover);
      li.appendChild(main);
      li.appendChild(tags);
      li.appendChild(play);
      li.addEventListener('click', () => playAt(i));
      ul.appendChild(li);
    });

    player.load(state.playlist, 0, false);
    renderTrace(data.agent_trace || [], data.metrics || {});
  }

  function renderSources(citations) {
    const row = $('#sourceRow');
    row.innerHTML = '';
    if (!citations || !citations.length) {
      row.hidden = true;
      return;
    }
    row.hidden = false;
    const label = document.createElement('span');
    label.className = 'source-chip';
    label.textContent = '知识依据';
    label.style.cursor = 'default';
    row.appendChild(label);
    citations.forEach((c) => {
      const chip = document.createElement('span');
      chip.className = 'source-chip';
      chip.textContent = `${c.id} · ${c.title} / ${c.section}`;
      chip.title = c.snippet + '\n来源：' + c.source + '（' + c.path + '）';
      row.appendChild(chip);
    });
  }

  /* ---------------- 渲染轨迹 ---------------- */
  const STEP_LABELS = {
    plan: '规划需求',
    search_knowledge: '检索知识库',
    search_catalog: '召回曲库',
    build_playlist: '多样性重排',
    compose: '生成文案与理由',
    validate: '校验输出',
    retrieve: '检索片段',
    generate: '生成回答',
    direct_api_fallback: '直接回答',
    llm_direct: '直接模型',
    validate_citations: '校验引用',
    guardrail: '范围检查'
  };

  function renderTrace(trace, metrics) {
    state.lastTrace = trace || [];
    state.lastMetrics = metrics || null;
    $('#traceCount').textContent = String((trace || []).length);
    const list = $('#traceList');
    list.innerHTML = '';
    if (!trace || !trace.length) {
      list.innerHTML = '<li class="empty">还没有运行记录</li>';
      $('#metrics').innerHTML = '';
      $('#traceMeta').textContent = '生成一次歌单或问答后显示工具调用。';
      return;
    }
    trace.forEach((step) => {
      const li = document.createElement('li');
      li.className = 'trace-item ' + (step.status === 'fallback' || step.status === 'degraded' ? 'fallback' : (step.status === 'empty' || step.status === 'failed' ? 'empty' : ''));
      const dot = document.createElement('span');
      dot.className = 'trace-dot';
      const head = document.createElement('div');
      head.className = 'trace-head';
      const b = document.createElement('b');
      b.textContent = STEP_LABELS[step.step] || step.step;
      const em = document.createElement('em');
      em.textContent = step.tool || '';
      const span = document.createElement('span');
      span.textContent = (step.ms != null ? step.ms + ' ms · ' : '') + (step.status || '');
      head.appendChild(b);
      head.appendChild(em);
      head.appendChild(span);
      const detail = document.createElement('div');
      detail.className = 'trace-detail';
      detail.textContent = step.detail || '';
      li.appendChild(dot);
      li.appendChild(head);
      li.appendChild(detail);
      list.appendChild(li);
    });

    const m = metrics || {};
    const usage = m.usage || {};
    const items = [
      ['总耗时', ((m.total_ms || 0) / 1000).toFixed(1) + ' s'],
      ['LLM 调用', String(m.llm_calls != null ? m.llm_calls : '—')],
      ['Token', String(usage.total_tokens != null ? usage.total_tokens : '—')],
      ['Provider', m.provider || '—'],
      ['模型', m.model || '—'],
      ['Prompt', m.prompt_version || m.plan_prompt_version || '—']
    ];
    $('#metrics').innerHTML = items.map(([k, v]) =>
      `<div class="metric"><b>${escapeHtml(v)}</b><span>${escapeHtml(k)}</span></div>`
    ).join('');
    $('#traceMeta').textContent = '每次生成/问答的完整工具调用、耗时与失败降级。';
  }

  /* ---------------- 生成 ---------------- */
  let thinkTimer = null;
  function startThinking() {
    const box = $('#thinking');
    const txt = $('#thinkText');
    const bar = $('#thinkBar');
    const steps = ['Agent 正在规划需求…', '检索策展知识…', '召回曲库候选…', '执行多样性重排…', '生成文案并校验引用…'];
    box.hidden = false;
    $('#statusText').textContent = 'Agent 运行中…';
    bar.style.width = '6%';
    let i = 0;
    const started = Date.now();
    clearInterval(thinkTimer);
    thinkTimer = setInterval(() => {
      i = Math.min(i + 1, steps.length - 1);
      txt.textContent = steps[i];
      const pct = Math.min(90, 8 + ((Date.now() - started) / 22000) * 82);
      bar.style.width = pct.toFixed(0) + '%';
    }, 1300);
  }

  function stopThinking(ok) {
    clearInterval(thinkTimer);
    thinkTimer = null;
    $('#thinkBar').style.width = '100%';
    setTimeout(() => { $('#thinking').hidden = true; }, ok ? 220 : 0);
  }

  function hasUserIntent() {
    return $('#prompt').value.trim().length > 0 ||
      state.moods.size > 0 || state.scenes.size > 0 || state.genres.size > 0;
  }

  async function generate(isRegenerate) {
    if (state.busy) return;
    if (!isRegenerate && !hasUserIntent()) {
      log('WARN', '空输入：未提供描述且未选择标签');
      toast('请先描述你的心情，或至少选择一个标签');
      return;
    }

    state.busy = true;
    $('#generate').disabled = true;
    $('#shuffleBtn').disabled = true;
    startThinking();
    const started = Date.now();

    try {
      const filters = {
        moods: Array.from(state.moods),
        scenes: Array.from(state.scenes),
        genres: Array.from(state.genres),
        lang: state.lang,
        energy: state.energy,
        energy_set: state.energySet,
        count: state.count,
        variation: isRegenerate ? Math.random() : 0
      };
      const data = await api('/api/generate', {
        method: 'POST',
        body: { query: $('#prompt').value, filters }
      });
      log('INFO', '生成返回', { kind: data.kind, ms: Date.now() - started });

      if (data.kind === 'clarify') {
        switchTab('playlist');
        $('#playlistTitle').textContent = '需要再补充一点信息';
        $('#metaLine').textContent = 'Agent 选择先追问，而不是硬生成';
        $('#insight').innerHTML = '<span class="warn">' + escapeHtml(data.answer) + '</span>';
        $('#sourceRow').hidden = true;
        $('#playlist').innerHTML = '<li class="empty">回答上面的追问后，再点一次“让 Agent 生成歌单”。</li>';
        renderTrace(data.agent_trace || [], data.metrics || {});
        $('#statusText').textContent = '等待补充信息';
        toast('Agent 需要更多线索');
      } else if (data.kind === 'refusal') {
        switchTab('playlist');
        $('#playlistTitle').textContent = '超出可处理范围';
        $('#metaLine').textContent = 'Guardrail 拦截';
        $('#insight').innerHTML = '<span class="warn">' + escapeHtml(data.answer) + '</span>';
        $('#sourceRow').hidden = true;
        $('#playlist').innerHTML = '<li class="empty">可以改为描述一个听歌场景，例如“深夜写代码，想安静一点”。</li>';
        renderTrace(data.agent_trace || [], data.metrics || {});
        $('#statusText').textContent = '请求被拦截';
      } else {
        renderPlaylist(data);
        $('#statusText').textContent = '已生成 ' + state.playlist.length + ' 首';
        toast('歌单已生成');
      }
    } catch (err) {
      log('ERROR', '生成失败', { message: String(err.message || err) });
      toast('生成失败：' + (err.message || '请检查服务是否启动'));
      $('#statusText').textContent = '生成失败';
      $('#insight').innerHTML = '<span class="warn">生成失败：' + escapeHtml(err.message || '未知错误') + '</span>';
    } finally {
      state.busy = false;
      $('#generate').disabled = false;
      $('#shuffleBtn').disabled = false;
      stopThinking(true);
    }
  }

  /* ---------------- 知识问答 ---------------- */
  async function ask() {
    const question = $('#question').value.trim();
    if (!question) {
      toast('请先输入问题');
      return;
    }
    if (state.busy) return;
    state.busy = true;
    $('#askBtn').disabled = true;
    $('#askBtn').textContent = '检索中…';
    $('#answerCard').hidden = true;
    $('#askEmpty').hidden = true;
    $('#statusText').textContent = 'RAG 检索中…';

    try {
      const data = await api('/api/ask', {
        method: 'POST',
        body: { question, k: 4 }
      });
      renderAnswer(data);
      renderTrace(data.agent_trace || [], data.metrics || {});
      $('#statusText').textContent = data.fallback_direct
        ? (data.sufficient ? '知识库未命中，已调用模型直接回答（无知识库引用）' : '知识库未命中，模型也无法确认')
        : (data.sufficient ? '已生成带出处的回答' : '资料不足，已拒答');
    } catch (err) {
      log('ERROR', '问答失败', { message: String(err.message || err) });
      $('#answerCard').hidden = false;
      $('#answerStatus').textContent = '调用失败';
      $('#answerStatus').classList.add('bad');
      $('#answerBody').textContent = err.message || '请检查服务是否启动';
      $('#citationList').innerHTML = '';
      toast('问答失败');
    } finally {
      state.busy = false;
      $('#askBtn').disabled = false;
      $('#askBtn').textContent = '提问';
    }
  }

  function renderAnswer(data) {
    $('#askEmpty').hidden = true;
    $('#answerCard').hidden = false;
    const status = $('#answerStatus');
    const direct = Boolean(data.fallback_direct);
    status.classList.toggle('bad', !data.sufficient && !direct);
    const m = data.metrics || {};
    status.textContent = direct
      ? `${data.sufficient ? '知识库未命中，模型直接回答' : '知识库未命中，模型也无法确认'} · ${((m.total_ms || 0) / 1000).toFixed(1)}s · ${m.model || m.provider || ''}`
      : (data.sufficient
        ? `依据 ${data.citations.length} 个知识片段回答 · ${((m.total_ms || 0) / 1000).toFixed(1)}s · ${m.model || m.provider || ''}`
        : `资料不足，已拒答 · ${(m.total_ms / 1000).toFixed(1)}s`);
    $('#answerBody').innerHTML = withCitations(data.answer || '');

    const box = $('#citationList');
    box.innerHTML = '';
    const details = data.citation_details || data.hits || [];
    if (!details.length) {
      box.innerHTML = direct
        ? '<div class="citation-item"><span>知识库未命中；以下为模型直接回答，未使用知识库引用，请自行核对。</span></div>'
        : '<div class="citation-item"><span>本次没有引用知识片段。</span></div>';
      return;
    }
    details.forEach((c, i) => {
      const id = c.id || ('K' + (i + 1));
      const div = document.createElement('div');
      div.className = 'citation-item';
      div.innerHTML = `<b>[${escapeHtml(id)}] ${escapeHtml(c.title || '')} / ${escapeHtml(c.section || '')}</b>` +
        `<br><span>${escapeHtml(c.snippet || '')}</span>`;
      box.appendChild(div);
    });
    if (data.citation_valid === false) {
      const warn = document.createElement('div');
      warn.className = 'citation-item';
      warn.innerHTML = '<span>⚠ 引用校验未通过，已降级为抽取式回答。</span>';
      box.appendChild(warn);
    }
  }

  /* ---------------- 实验6 · Harness ---------------- */
  async function runHarness() {
    const goal = $('#harnessGoal').value.trim();
    if (!goal) {
      toast('请先输入 Harness 任务目标');
      return;
    }
    const btn = $('#runHarness');
    btn.disabled = true;
    btn.textContent = '运行中…';
    $('#harnessStatus').className = 'harness-status';
    $('#harnessStatus').textContent = 'Harness 正在运行：模型决策 → 工具校验/执行 → 结果回传…';
    $('#harnessFinal').hidden = true;
    $('#harnessTrace').innerHTML = '';
    state.busy = true;
    const started = Date.now();
    try {
      const data = await api('/api/agent', {
        method: 'POST',
        body: {
          goal,
          max_steps: Number($('#harnessSteps').value || 6),
          confirm: $('#harnessConfirm').value
        },
        timeout: 300000
      });
      renderHarness(data);
      log('INFO', 'Harness 完成', { run_id: data.run_id, status: data.status, steps: data.steps });
      toast('Harness 状态：' + data.status + '（' + ((Date.now() - started) / 1000).toFixed(1) + 's）');
    } catch (err) {
      log('ERROR', 'Harness 失败', { message: String(err.message || err) });
      $('#harnessStatus').className = 'harness-status bad';
      $('#harnessStatus').textContent = 'Harness 调用失败：' + (err.message || '请检查服务');
      toast('Harness 调用失败');
    } finally {
      state.busy = false;
      btn.disabled = false;
      btn.textContent = '运行 Agent';
    }
  }

  function renderHarness(data) {
    const status = $('#harnessStatus');
    const ok = data.status === 'completed';
    status.className = 'harness-status ' + (ok ? 'ok' : 'bad');
    status.textContent = `run_id ${data.run_id} · ${data.status} · ${data.steps} 步 · ${data.tool_calls} 次工具 · ${(data.duration_ms / 1000).toFixed(1)}s · ${data.reason || ''}`;

    const list = $('#harnessTrace');
    list.innerHTML = '';
    (data.trace || []).forEach((item) => {
      const li = document.createElement('li');
      li.className = 'trace-item ' + (item.status === 'error' || item.status === 'rejected' ? 'fallback' : '');
      const dot = document.createElement('span');
      dot.className = 'trace-dot';
      const head = document.createElement('div');
      head.className = 'trace-head';
      const title = document.createElement('b');
      if (item.event === 'model') title.textContent = '模型决策';
      else if (item.event === 'tool') title.textContent = '工具 · ' + item.tool;
      else if (item.event === 'confirmation') title.textContent = '人工确认';
      else if (item.event === 'final_check') title.textContent = '结果检查';
      else if (item.event === 'tool_validate') title.textContent = '参数校验';
      else title.textContent = item.event || '事件';
      const badge = document.createElement('em');
      badge.textContent = item.status || '';
      const meta = document.createElement('span');
      meta.textContent = 'step ' + (item.step || '—') + (item.duration_ms != null ? ' · ' + item.duration_ms + ' ms' : '');
      head.appendChild(title);
      head.appendChild(badge);
      head.appendChild(meta);
      const detail = document.createElement('div');
      detail.className = 'trace-detail';
      if (item.event === 'model') {
        detail.textContent = (item.raw || '').slice(0, 300);
      } else if (item.event === 'tool') {
        detail.textContent = '参数 ' + JSON.stringify(item.arguments || {}) + ' → ' + JSON.stringify(item.result || {});
      } else {
        detail.textContent = item.detail || '';
      }
      li.appendChild(dot);
      li.appendChild(head);
      li.appendChild(detail);
      list.appendChild(li);
    });

    const final = $('#harnessFinal');
    final.hidden = false;
    const answer = (data.final && data.final.answer) || data.reason || '—';
    const ids = (data.final && data.final.song_ids) || [];
    final.innerHTML = `<b>${escapeHtml(ok ? '任务完成' : '未通过最终检查')}</b><br>${escapeHtml(answer)}` +
      (ids.length ? `<div class="ids">song_ids：${escapeHtml(ids.join(', '))}</div>` : '') +
      `<div class="ids">运行记录：logs/agent_runs.jsonl · ${escapeHtml(data.run_id || '')}</div>`;
  }

  /* ---------------- 标签页 ---------------- */
  function switchTab(name) {
    $$('.tab').forEach((t) => t.classList.toggle('on', t.dataset.tab === name));
    $$('.tab-panel').forEach((p) => { p.hidden = p.id !== 'panel-' + name; });
  }

  function bindTabs() {
    $$('.tab').forEach((tab) => {
      tab.addEventListener('click', () => switchTab(tab.dataset.tab));
    });
  }

  /* ---------------- 导出 ---------------- */
  function exportList() {
    if (!state.playlist.length) {
      toast('还没有歌单可以导出');
      return;
    }
    const lines = state.playlist.map((t, i) =>
      `${i + 1}. ${t.title} - ${t.artist}  [${t.match}%]  ${t.genre}\n   ${(t.reasons || []).join(' / ')}`
    );
    const text = 'EchoMind · AI 个性化歌单\n' +
      `共 ${state.playlist.length} 首 · ${state.lastResult && state.lastResult.title ? state.lastResult.title : ''}\n` +
      '------------------------\n' + lines.join('\n');
    copyText(text).then(() => {
      log('INFO', '歌单已导出', { count: state.playlist.length });
      toast('歌单已复制到剪贴板');
    });
  }

  /* ---------------- 实验8：任务状态 ---------------- */
  const TASK_LABELS = {
    queued: '排队中', running: '处理中', succeeded: '成功',
    failed: '失败', cancelled: '已取消'
  };
  let taskId = localStorage.getItem('echomind.task_id') || '';
  let taskPoll = null;
  function taskSession() {
    let sid = localStorage.getItem('echomind.session_id');
    if (!sid) {
      sid = 'session-' + Math.random().toString(16).slice(2, 12);
      localStorage.setItem('echomind.session_id', sid);
    }
    return sid;
  }

  function renderTask(task) {
    if (!task) return;
    taskId = task.task_id;
    localStorage.setItem('echomind.task_id', taskId);
    const status = $('#taskStatus');
    const text = TASK_LABELS[task.status] || task.status;
    status.className = 'task-status' + (task.status === 'succeeded' ? ' good' : (task.status === 'failed' || task.status === 'cancelled' ? ' bad' : ''));
    status.textContent = '任务 ' + task.task_id + ' · ' + text + ' · ' + task.kind +
      (task.cancel_requested && task.status === 'running' ? '（已请求取消，等待当前调用结束）' : '');
    const terminal = ['succeeded', 'failed', 'cancelled'].includes(task.status);
    $('#taskCancel').disabled = terminal;
    $('#taskRetry').disabled = !terminal;
    const box = $('#taskResult');
    if (terminal && (task.result || task.error)) {
      box.hidden = false;
      if (task.error) {
        box.textContent = '错误：' + (task.error.code || 'ERROR') + '\n' + (task.error.message || '');
      } else {
        const r = task.result || {};
        let body = '';
        if (r.answer) body = r.answer + '\n\n引用：' + ((r.citations || []).join(', ') || '无');
        else if (r.title) body = r.title + '\n' + (r.summary || '') + '\n歌曲数：' + ((r.playlist && r.playlist.tracks) || []).length;
        else if (r.status) body = '状态：' + r.status + '\n' + (r.reason || '');
        else body = JSON.stringify(r, null, 2).slice(0, 4000);
        box.textContent = body;
      }
    } else {
      box.hidden = true;
    }
    const list = $('#taskTrace');
    list.innerHTML = '';
    const steps = (task.result && (task.result.agent_trace || task.result.trace)) || [];
    steps.forEach((s) => {
      const li = document.createElement('li');
      li.textContent = (s.step || s.tool || 'step') + ' · ' + (s.status || '') +
        (s.ms !== undefined ? ' · ' + s.ms + 'ms' : '') + (s.detail ? ' · ' + s.detail : '');
      list.appendChild(li);
    });
  }

  async function pollTask() {
    if (!taskId) return;
    try {
      const data = await api('/api/tasks/' + encodeURIComponent(taskId), { timeout: 8000 });
      renderTask(data.task);
      if (['succeeded', 'failed', 'cancelled'].includes(data.task.status)) {
        clearInterval(taskPoll); taskPoll = null;
      }
    } catch (err) {
      $('#taskStatus').className = 'task-status bad';
      $('#taskStatus').textContent = '轮询失败：' + (err.message || err);
    }
  }

  async function submitTask(force) {
    const kind = $('#taskKind').value;
    const text = $('#taskInput').value.trim();
    if (!text && !force) { toast('请输入任务内容'); return; }
    let input = {};
    if (kind === 'ask') input = { question: text };
    else if (kind === 'generate') input = { query: text, filters: {} };
    else input = { goal: text, max_steps: 4, confirm: 'reject' };
    try {
      const data = await api('/api/tasks', {
        method: 'POST', timeout: 10000,
        body: { kind: kind, input: input, session_id: taskSession() }
      });
      taskId = data.task.task_id;
      localStorage.setItem('echomind.task_id', taskId);
      renderTask(data.task);
      if (taskPoll) clearInterval(taskPoll);
      taskPoll = setInterval(pollTask, 700);
    } catch (err) {
      $('#taskStatus').className = 'task-status bad';
      $('#taskStatus').textContent = '提交失败：' + (err.message || err);
    }
  }

  async function cancelTask() {
    if (!taskId) return;
    try {
      const data = await api('/api/tasks/' + encodeURIComponent(taskId) + '/cancel', { method: 'POST' });
      renderTask(data.task);
      $('#taskStatus').textContent += '（已请求取消）';
    } catch (err) { toast('取消失败：' + err.message); }
  }

  async function retryTask() {
    if (!taskId) return;
    try {
      const data = await api('/api/tasks/' + encodeURIComponent(taskId) + '/retry', { method: 'POST' });
      taskId = data.task.task_id;
      localStorage.setItem('echomind.task_id', taskId);
      renderTask(data.task);
      if (taskPoll) clearInterval(taskPoll);
      taskPoll = setInterval(pollTask, 700);
    } catch (err) { toast('重试失败：' + err.message); }
  }

  /* ---------------- 健康检查 ---------------- */
  async function loadHealth() {
    try {
      const data = await api('/api/health', { timeout: 8000 });
      state.health = data;
      const badge = $('#modelBadge');
      const mock = data.provider === 'mock';
      badge.classList.toggle('warn', mock);
      badge.textContent = mock
        ? '离线规则模式 · 未调用云端'
        : `${data.model || data.model_configured} · ${data.provider}`;
      badge.title = mock
        ? '当前为规则 fallback；设置 ECHOMIND_PROVIDER=cloud 或 auto 可调用云端。'
        : `模型：${data.model}；知识库 ${data.knowledge.chunks} 片段；曲库 ${data.catalog.usable} 首`;
      $('#statusText').textContent = mock ? '离线规则模式' : '知识库就绪 · ' + data.knowledge.chunks + ' 片段';
      log('INFO', '健康检查完成', {
        provider: data.provider, model: data.model,
        chunks: data.knowledge.chunks, songs: data.catalog.usable
      });
    } catch (err) {
      $('#modelBadge').textContent = '服务未连接';
      $('#modelBadge').classList.add('warn');
      $('#statusText').textContent = '服务未连接';
      log('ERROR', '健康检查失败', { message: String(err.message || err) });
      toast('无法连接本地服务，请先运行 python app.py');
    }
  }

  /* ---------------- 事件 ---------------- */
  function bindEvents() {
    $('#generate').addEventListener('click', () => generate(false));
    $('#shuffleBtn').addEventListener('click', () => generate(true));
    $('#exportBtn').addEventListener('click', exportList);
    $('#askBtn').addEventListener('click', ask);
    $('#question').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') ask();
    });
    $('#runHarness').addEventListener('click', runHarness);
    $('#taskSubmit').addEventListener('click', submitTask);
    $('#taskCancel').addEventListener('click', cancelTask);
    $('#taskRetry').addEventListener('click', retryTask);

    $('#energy').addEventListener('input', (e) => {
      state.energy = Number(e.target.value);
      state.energySet = true;
      $('#energyVal').textContent = state.energy;
    });
    $('#count').addEventListener('input', (e) => {
      state.count = Number(e.target.value);
      $('#countVal').textContent = state.count;
    });
    $('#lang').addEventListener('change', (e) => { state.lang = e.target.value; });

    $('#playBtn').addEventListener('click', () => player.toggle());
    $('#prev').addEventListener('click', () => player.prev());
    $('#next').addEventListener('click', () => player.next(false));
    $('#shuffle').addEventListener('click', () => player.toggleShuffle());
    $('#repeat').addEventListener('click', () => player.cycleRepeat());
    $('#volume').addEventListener('input', (e) => player.setVolume(e.target.value / 100));

    const seekBar = $('#seekBar');
    let seeking = false;
    function ratioFromEvent(e) {
      const rect = seekBar.getBoundingClientRect();
      return clamp((e.clientX - rect.left) / rect.width, 0, 1);
    }
    seekBar.addEventListener('pointerdown', (e) => {
      seeking = true;
      if (seekBar.setPointerCapture) seekBar.setPointerCapture(e.pointerId);
      player.seekRatio(ratioFromEvent(e));
    });
    seekBar.addEventListener('pointermove', (e) => { if (seeking) player.seekRatio(ratioFromEvent(e)); });
    seekBar.addEventListener('pointerup', () => { seeking = false; });
    seekBar.addEventListener('pointercancel', () => { seeking = false; });

    document.addEventListener('keydown', (e) => {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input' || tag === 'select') return;
      if (e.code === 'Space') { e.preventDefault(); player.toggle(); }
      else if (e.code === 'ArrowRight') player.next(false);
      else if (e.code === 'ArrowLeft') player.prev();
    });
  }

  /* ---------------- 启动 ---------------- */
  function init() {
    log('INFO', '应用启动');
    buildChips($('#moodChips'), MOODS, 'moods');
    buildChips($('#sceneChips'), SCENES, 'scenes');
    buildChips($('#genreChips'), GENRES, 'genres');
    buildPresets();
    buildAskExamples();
    bindTabs();
    bindEvents();
    loadHealth();
    if (taskId) { pollTask(); taskPoll = setInterval(pollTask, 1200); }

    const params = new URLSearchParams(location.search);
    if (params.has('demo')) {
      setTimeout(() => generate(false), 500);
    }
    if (params.has('ask_demo')) {
      switchTab('ask');
      $('#question').value = '健身歌单的 BPM 和能量区间是多少？';
      setTimeout(() => ask(), 500);
    }
    if (params.has('ask_trace_demo')) {
      switchTab('ask');
      $('#question').value = '健身歌单的 BPM 和能量区间是多少？';
      setTimeout(async () => {
        try { await ask(); switchTab('trace'); } catch (e) { /* 页面已有错误提示 */ }
      }, 500);
    }
    if (params.has('task_demo_fail')) {
      switchTab('tasks');
      $('#taskKind').value = 'ask';
      $('#taskInput').value = '';
      setTimeout(() => submitTask(true), 500);
    }
    if (params.has('task_demo')) {
      switchTab('tasks');
      $('#taskKind').value = 'ask';
      $('#taskInput').value = '健身歌单的 BPM 和能量区间是多少？';
      setTimeout(submitTask, 500);
    }
    if (params.has('harness_replay')) {
      switchTab('harness');
      fetch('lab6/outputs/real_normal.json', { cache: 'no-store' })
        .then((res) => res.json())
        .then((data) => {
          renderHarness(data);
          $('#harnessStatus').textContent = '[回放] ' + $('#harnessStatus').textContent;
          $('#harnessGoal').value = data.goal || $('#harnessGoal').value;
        })
        .catch((err) => {
          $('#harnessStatus').className = 'harness-status bad';
          $('#harnessStatus').textContent = '回放失败：' + err.message;
        });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
