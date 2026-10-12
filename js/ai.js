/* ============================================================
 *  ai.js — “AI” 推荐引擎（Demo 版）
 *
 *  真实产品里这一层是：语义理解 → 向量召回 → 大模型重排。
 *  这里用一个「可解释的规则 + 加权打分器」模拟同样的交互体验：
 *    1) parsePrompt()  把自然语言解析成用户画像
 *    2) scoreSong()    对每首歌按 情绪/场景/风格/能量/语种/节奏 打分
 *    3) recommend()    加歌手去重惩罚做多样性重排，输出匹配度与推荐理由
 * ============================================================ */

const AIEngine = (function () {
  'use strict';

  const MOODS  = ['治愈','元气','深夜','孤独','怀旧','浪漫','专注','热血','平静','忧郁'];
  const SCENES = ['通勤','学习','健身','睡前','咖啡馆','雨天','派对','旅行','加班','独处'];
  const GENRES = ['Indie Pop','Synthwave','Dream Pop','民谣','EDM','Lo-fi','Post Rock','City Pop',
                  'Metal','Jazz','Indie Rock','Pop Rock','Bedroom Pop','Ambient','R&B','Future Bass',
                  'Bossa Nova','Synth Pop','Folk','Techno','Ballad','Soul'];

  /* ---------------- 语义规则表 ---------------- */
  const RULES = [
    { keys:['深夜','凌晨','熬夜','失眠','睡不着','夜里','半夜'],
      moods:['深夜','孤独'], scenes:['深夜'], energy:-18, label:'深夜时段' },

    { keys:['治愈','温暖','疗愈','解压','放松'],
      moods:['治愈'], scenes:['独处'], energy:-10, label:'治愈需求' },

    { keys:['emo','难过','心情不好','伤感','失落','想哭'],
      moods:['忧郁'], scenes:['独处'], energy:-12, label:'低落情绪' },

    { keys:['元气','开心','兴奋','活力','起床','元气满满','好心情'],
      moods:['元气'], energy:+14, label:'元气满满' },

    { keys:['通勤','上班路上','地铁','公交','开车'],
      scenes:['通勤'], energy:+4, label:'通勤场景' },

    { keys:['学习','专注','写代码','编程','工作','图书馆','论文','自习','考试','码字'],
      moods:['专注'], scenes:['学习','加班'], energy:-12, label:'专注模式' },

    { keys:['健身','跑步','运动','撸铁','锻炼','燃脂','打球'],
      moods:['热血'], scenes:['健身'], energy:+28, label:'运动燃脂' },

    { keys:['睡前','睡觉','睡了','入睡','助眠','冥想','哄睡','晚安'],
      moods:['平静'], scenes:['睡前'], energy:-24, label:'睡前放松' },

    { keys:['雨天','下雨','阴天','雨声'],
      scenes:['雨天'], moods:['忧郁','平静'], energy:-8, label:'雨天氛围' },

    { keys:['咖啡','下午茶','看书','阅读','悠闲','brunch'],
      scenes:['咖啡馆'], moods:['平静'], energy:-6, label:'咖啡馆时光' },

    { keys:['旅行','自驾','公路','出游','海边','飞机','火车'],
      scenes:['旅行'], moods:['元气','治愈'], energy:+6, label:'在旅途中' },

    { keys:['派对','蹦迪','聚会','夜店','嗨起来'],
      scenes:['派对'], moods:['元气','热血'], energy:+30, label:'派对能量' },

    { keys:['怀旧','老歌','回忆','青春','童年','九十年代','80年代','90年代'],
      moods:['怀旧'], energy:-6, label:'怀旧滤镜' },

    { keys:['浪漫','恋爱','约会','心动','甜蜜','告白','暗恋'],
      moods:['浪漫'], energy:-4, label:'浪漫氛围' },

    { keys:['孤独','一个人','独处','寂寞','发呆'],
      moods:['孤独','平静'], scenes:['独处'], energy:-10, label:'独处时刻' },

    { keys:['热血','励志','奋斗','加油','力量','燃起来'],
      moods:['热血'], energy:+24, label:'热血励志' },

    { keys:['慢歌','舒缓','柔和','不吵','轻一点','安静','静一点'],
      moods:['平静'], tempo:'slow', energy:-14, label:'节奏舒缓' },

    { keys:['快歌','节奏感','带感','律动','动感'],
      tempo:'fast', energy:+18, label:'节奏动感' },

    { keys:['中文','华语','国语'], lang:'华语', label:'华语偏好' },
    { keys:['英文','英语','欧美'], lang:'英语', label:'英语偏好' },
    { keys:['纯音乐','无人声','器乐','instrumental'], lang:'纯音乐', label:'纯音乐偏好' },

    { keys:['电子','电音','synth','合成器','edm','dj'],
      genres:['EDM','Synthwave','Synth Pop','Future Bass','Techno'], label:'电子音色' },

    { keys:['摇滚','rock','吉他','乐队'],
      genres:['Indie Rock','Pop Rock','Metal','Post Rock'], label:'摇滚质感' },

    { keys:['民谣','folk','木吉他','清新'],
      genres:['民谣','Folk','Bossa Nova'], label:'民谣清新' },

    { keys:['爵士','jazz','慵懒','soul','r&b','rnb','蓝调'],
      genres:['Jazz','Soul','R&B','Bossa Nova'], label:'爵士 / R&B' },

    { keys:['lofi','lo-fi','低保真','白噪音'],
      genres:['Lo-fi','Ambient'], label:'Lo-fi 低保真' },

    { keys:['流行','pop','热门','好听','city pop'],
      genres:['Indie Pop','City Pop','Synth Pop','Dream Pop'], label:'流行悦耳' }
  ];

  /* ---------------- 工具 ---------------- */
  function hash(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return ((h >>> 0) % 1000) / 1000;   // 0 ~ 1 的稳定伪随机
  }
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  /* ---------------- 1. 语义解析 ---------------- */
  function parsePrompt(text, base) {
    base = base || {};
    const raw = String(text || '').toLowerCase();

    const profile = {
      moods:  new Set(base.moods  || []),
      scenes: new Set(base.scenes || []),
      genres: new Set(base.genres || []),
      lang:   base.lang && base.lang !== 'any' ? base.lang : 'any',
      energy: typeof base.energy === 'number' ? base.energy : 50,
      tempo:  null,
      hits:   []
    };

    RULES.forEach(function (rule) {
      const hit = rule.keys.some(function (k) { return raw.indexOf(k) >= 0; });
      if (!hit) return;
      profile.hits.push(rule.label);
      (rule.moods  || []).forEach(function (m) { profile.moods.add(m); });
      (rule.scenes || []).forEach(function (s) { profile.scenes.add(s); });
      (rule.genres || []).forEach(function (g) { profile.genres.add(g); });
      if (rule.lang)  profile.lang  = rule.lang;   // 描述里的语种优先于下拉框
      if (rule.tempo) profile.tempo = rule.tempo;
      if (rule.energy) profile.energy += rule.energy;
    });

    profile.energy = clamp(profile.energy, 0, 100);
    profile.moods  = Array.from(profile.moods);
    profile.scenes = Array.from(profile.scenes);
    profile.genres = Array.from(profile.genres);
    return profile;
  }

  /* ---------------- 2. 单曲打分 ---------------- */
  function scoreSong(song, p) {
    let score = 34;
    const reasons = [];

    // 情绪
    const moodHits = song.moods.filter(function (m) { return p.moods.indexOf(m) >= 0; });
    if (moodHits.length) {
      score += Math.min(moodHits.length, 2) * 15;
      reasons.push('情绪命中 ' + moodHits.slice(0, 2).join('/'));
    }

    // 场景
    const sceneHits = song.scenes.filter(function (s) { return p.scenes.indexOf(s) >= 0; });
    if (sceneHits.length) {
      score += Math.min(sceneHits.length, 2) * 13;
      reasons.push('适配场景 ' + sceneHits.slice(0, 2).join('/'));
    }

    // 风格
    if (p.genres.indexOf(song.genre) >= 0) {
      score += 11;
      reasons.push('风格 ' + song.genre);
    }

    // 能量贴合（0 ~ 24 分）
    const eDiff = Math.abs(song.energy - p.energy);
    score += 24 * (1 - eDiff / 110);
    if (eDiff < 12) reasons.push('能量值吻合');

    // 语种
    if (p.lang !== 'any') {
      if (song.lang === p.lang) { score += 7; reasons.push('语种 ' + song.lang); }
      else { score -= 6; }
    }

    // 节奏
    if (p.tempo === 'slow' && song.tempo <= 92)  { score += 5; reasons.push('节奏舒缓 ' + song.tempo + 'BPM'); }
    if (p.tempo === 'fast' && song.tempo >= 118) { score += 5; reasons.push('节奏带感 ' + song.tempo + 'BPM'); }

    return { score: score, reasons: reasons };
  }

  /* ---------------- 3. 召回 + 重排 ---------------- */
  function recommend(profile, library, count, seed) {
    // 异常处理：曲库缺失或为空时返回空结果，交由调用方提示用户，不抛出异常
    if (!Array.isArray(library) || library.length === 0) return [];

    const scored = library.map(function (song) {
      const r = scoreSong(song, profile);
      return Object.assign({}, song, {
        reasons: r.reasons.length ? r.reasons : ['声学特征与你的偏好向量接近'],
        _score: r.score + hash(song.id + '#' + (seed || 0)) * 4
      });
    }).sort(function (a, b) { return b._score - a._score; });

    const want = Math.max(1, Math.min(count, library.length));
    const picked = [];
    const artistUsed = {};      // 同一歌手重复出现要扣分 → 保证多样性
    const MAX_PER_ARTIST = 2;
    const pool = scored.slice();

    while (picked.length < want && pool.length) {
      let bestIdx = 0, bestVal = -Infinity;
      for (let i = 0; i < pool.length; i++) {
        const used = artistUsed[pool[i].artist] || 0;
        // 每重复一次扣 20 分；超过上限的歌手压到底（仅在没得选时才会被选中）
        let val = pool[i]._score - used * 20;
        if (used >= MAX_PER_ARTIST) val -= 999;
        if (val > bestVal) { bestVal = val; bestIdx = i; }
      }
      const chosen = pool.splice(bestIdx, 1)[0];
      artistUsed[chosen.artist] = (artistUsed[chosen.artist] || 0) + 1;
      picked.push(chosen);
    }

    // 原始分 → 展示用匹配度（58 ~ 99，且单调不增）
    let prev = 100;
    picked.forEach(function (t) {
      let m = clamp(Math.round(46 + t._score * 0.46), 58, 99);
      m = Math.min(m, prev);
      prev = m;
      t.match = m;
      t.reasons = t.reasons.slice(0, 3);
    });

    return picked;
  }

  /* ---------------- 4. 生成结语 ---------------- */
  function buildInsight(profile, list) {
    const parts = [];
    if (profile.moods.length)  parts.push('情绪 · ' + profile.moods.slice(0, 3).join('/'));
    if (profile.scenes.length) parts.push('场景 · ' + profile.scenes.slice(0, 3).join('/'));
    if (profile.genres.length) parts.push('风格 · ' + profile.genres.slice(0, 2).join('/'));
    if (profile.lang !== 'any') parts.push('语种 · ' + profile.lang);
    parts.push('能量目标 · ' + Math.round(profile.energy));

    if (!list.length) {
      return '没有找到符合条件的歌曲，请调整描述或减少筛选条件后重试。';
    }

    let head = 'AI 从你的描述里读到了：' + parts.join('　|　') + '。';
    if (profile.hits.length) {
      head += '<br>识别到的意图：<b style="color:#7fe7ff">' + profile.hits.join(' / ') + '</b>。';
    }
    head += '<br>已为你筛出 <b style="color:#7fe7ff">' + list.length + '</b> 首，按匹配度从高到低排列。';
    return head;
  }

  /* ---------------- 思考动画脚本 ---------------- */
  const THINKING_STEPS = [
    { text: '解析自然语言意图…',                  ms: 520 },
    { text: '抽取情绪 / 场景 / 风格标签…',         ms: 560 },
    { text: '在 12,480 首曲库中做向量召回…',       ms: 620 },
    { text: '按声学特征重排：能量 · 节奏 · 音色',   ms: 580 },
    { text: '生成个性化推荐理由…',                ms: 460 }
  ];

  return {
    MOODS: MOODS,
    SCENES: SCENES,
    GENRES: GENRES,
    THINKING_STEPS: THINKING_STEPS,
    parsePrompt: parsePrompt,
    scoreSong: scoreSong,
    recommend: recommend,
    buildInsight: buildInsight
  };
})();

window.AIEngine = AIEngine;
