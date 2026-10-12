/* ============================================================
 *  player.js — 播放器内核
 *
 *  ⚠️ Demo 说明：
 *  这里不加载真实音频文件，而是用 requestAnimationFrame 模拟播放进度，
 *  并用 canvas 绘制随「歌曲能量 / BPM」变化的频谱动画。
 *  要接真实音频，只需把 _step() 里的 position 累加换成 <audio> 的 timeupdate
 *  回调，并把 audio.play()/pause() 接到 play()/pause() 即可（见 README）。
 * ============================================================ */

class Player {
  constructor(opts) {
    opts = opts || {};
    this.playlist = [];
    this.index = -1;
    this.playing = false;
    this.position = 0;          // 当前播放位置（秒）
    this.volume = 0.8;
    this.shuffle = false;
    this.repeat = 'off';        // off | all | one

    this.onTrack = opts.onTrack || function () {};
    this.onTime  = opts.onTime  || function () {};
    this.onState = opts.onState || function () {};
    this.visualizer = opts.visualizer || null;   // { canvas, ctx }

    this._last = performance.now();
    this._step = this._step.bind(this);
    requestAnimationFrame(this._step);
  }

  /* ---------- 只读属性 ---------- */
  get current() {
    return this.index >= 0 ? this.playlist[this.index] : null;
  }
  get duration() {
    return this.current ? this.current.duration : 0;
  }

  /* ---------- 装载歌单 ---------- */
  load(list, index, autoplay) {
    this.playlist = Array.isArray(list) ? list : [];
    if (!this.playlist.length) {
      this.index = -1;
      this.position = 0;
      this.playing = false;
    } else {
      this.index = Math.min(Math.max(index || 0, 0), this.playlist.length - 1);
      this.position = 0;
    }
    this.onTrack(this.current, this.index);
    this.onTime(this.position, this.duration);
    if (autoplay && this.current) this.play();
    else { this.playing = false; this._emitState(); }
  }

  /* ---------- 播放控制 ---------- */
  play() {
    if (!this.current) return;
    this.playing = true;
    this._last = performance.now();
    this._emitState();
  }

  pause() {
    this.playing = false;
    this._emitState();
  }

  toggle() {
    this.playing ? this.pause() : this.play();
  }

  next(auto) {
    if (!this.playlist.length) return;

    // 单曲循环：由 _step 触发的自动切歌直接回到开头
    if (auto && this.repeat === 'one') {
      this.position = 0;
      this.onTime(0, this.duration);
      return;
    }

    if (this.shuffle && this.playlist.length > 1) {
      let n = this.index;
      while (n === this.index) n = Math.floor(Math.random() * this.playlist.length);
      this.index = n;
    } else if (this.index < this.playlist.length - 1) {
      this.index += 1;
    } else if (this.repeat === 'all') {
      this.index = 0;
    } else {
      // 播到最后一首：停在末尾
      this.position = this.duration;
      this.playing = false;
      this.onTime(this.position, this.duration);
      this._emitState();
      return;
    }

    this.position = 0;
    this.onTrack(this.current, this.index);
    this.onTime(0, this.duration);
    this._emitState();
  }

  prev() {
    if (!this.playlist.length) return;
    if (this.position > 3) {           // 播了 3 秒以上 → 回到本曲开头
      this.position = 0;
      this.onTime(0, this.duration);
      return;
    }
    this.index = this.index > 0 ? this.index - 1 : this.playlist.length - 1;
    this.position = 0;
    this.onTrack(this.current, this.index);
    this.onTime(0, this.duration);
  }

  seekRatio(r) {
    if (!this.current) return;
    this.position = Math.max(0, Math.min(1, r)) * this.duration;
    this.onTime(this.position, this.duration);
  }

  setVolume(v) {
    this.volume = Math.max(0, Math.min(1, v));
    this._emitState();
  }

  toggleShuffle() {
    this.shuffle = !this.shuffle;
    this._emitState();
  }

  cycleRepeat() {
    this.repeat = this.repeat === 'off' ? 'all' : (this.repeat === 'all' ? 'one' : 'off');
    this._emitState();
  }

  _emitState() {
    this.onState({
      playing: this.playing,
      shuffle: this.shuffle,
      repeat: this.repeat,
      volume: this.volume
    });
  }

  /* ---------- 主循环 ---------- */
  _step(now) {
    const dt = Math.min(0.3, (now - this._last) / 1000);
    this._last = now;

    if (this.playing && this.current) {
      this.position += dt;
      if (this.position >= this.duration) {
        this.position = this.duration;
        this.onTime(this.position, this.duration);
        this.next(true);
      } else {
        this.onTime(this.position, this.duration);
      }
    }

    this._drawViz(now);
    requestAnimationFrame(this._step);
  }

  /* ---------- 频谱可视化 ---------- */
  _drawViz(now) {
    if (!this.visualizer || !this.visualizer.ctx) return;
    const canvas = this.visualizer.canvas;
    const ctx = this.visualizer.ctx;
    const W = canvas.width, H = canvas.height;
    const t = now / 1000;

    ctx.clearRect(0, 0, W, H);

    const track = this.current;
    const energy = track ? track.energy / 100 : 0.5;
    const bpm = track ? track.tempo : 100;
    const bars = 40;
    const bw = W / bars;
    const speed = this.playing ? 1 : 0.3;
    const live = this.playing ? 1 : 0.34;     // 暂停时整体压低

    for (let i = 0; i < bars; i++) {
      const w1 = Math.sin(t * 2.3 * speed + i * 0.55) * 0.5 + 0.5;
      const w2 = Math.sin(t * 0.9 * speed + i * 0.21) * 0.5 + 0.5;

      let v = (0.14 + w1 * w2 * (0.42 + energy * 0.85)) * live;

      if (this.playing) {
        const beat = Math.pow(1 - ((t * bpm / 60) % 1), 3);   // 节拍脉冲
        v += beat * 0.3 * (0.35 + energy) * live;
      }

      v = Math.max(0.04, Math.min(1, v));
      const bh = v * H;
      const x = i * bw + bw * 0.18;

      const grad = ctx.createLinearGradient(0, H - bh, 0, H);
      grad.addColorStop(0, 'rgba(0,210,255,.95)');
      grad.addColorStop(1, 'rgba(108,92,231,.25)');
      ctx.fillStyle = grad;

      roundRect(ctx, x, H - bh, bw * 0.64, bh, 2);
      ctx.fill();
    }
  }
}

/* canvas 圆角矩形兼容封装 */
function roundRect(ctx, x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

window.Player = Player;
