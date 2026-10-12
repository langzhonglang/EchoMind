/* ============================================================
 *  data.js — 模拟曲库
 *  ⚠️ Demo 数据：所有歌曲 / 歌手 / 专辑均为虚构，仅用于演示推荐流程。
 *
 *  字段：
 *    duration 时长(秒)   energy 能量 0-100   tempo 速度 BPM
 *    moods    情绪标签    scenes 场景标签     era 年代   lang 语种
 *    c1/c2    封面渐变色
 * ============================================================ */

const SONGS = [
  { id:'s01', title:'午夜霓虹',   artist:'林昭',        album:'夜行记',   duration:214, genre:'Synthwave',
    moods:['深夜','孤独','怀旧'], scenes:['深夜','独处','通勤'], energy:45, tempo:92,  era:'2010s', lang:'华语', c1:'#6c5ce7', c2:'#00d2ff' },

  { id:'s02', title:'光合作用',   artist:'陈屿',        album:'晴天手册', duration:198, genre:'Indie Pop',
    moods:['元气','治愈'],       scenes:['旅行','咖啡馆','通勤'], energy:72, tempo:118, era:'2020s', lang:'华语', c1:'#22c55e', c2:'#a3e635' },

  { id:'s03', title:'Paper Planes', artist:'Neon Deer', album:'Soft Static', duration:246, genre:'Dream Pop',
    moods:['治愈','平静'],       scenes:['睡前','雨天'],       energy:30, tempo:78,  era:'2010s', lang:'英语', c1:'#38bdf8', c2:'#a78bfa' },

  { id:'s04', title:'第七个夏天', artist:'白雾电台',    album:'慢速旅行', duration:232, genre:'民谣',
    moods:['怀旧','治愈'],       scenes:['咖啡馆','旅行'],     energy:38, tempo:84,  era:'2010s', lang:'华语', c1:'#f59e0b', c2:'#fde68a' },

  { id:'s05', title:'心跳协议',   artist:'VOLT',        album:'Overdrive', duration:205, genre:'EDM',
    moods:['热血','元气'],       scenes:['健身','派对'],       energy:95, tempo:128, era:'2020s', lang:'纯音乐', c1:'#ef4444', c2:'#f97316' },

  { id:'s06', title:'雨后站台',   artist:'苏念',        album:'潮汐来信', duration:221, genre:'民谣',
    moods:['忧郁','怀旧'],       scenes:['雨天','通勤'],       energy:33, tempo:72,  era:'2020s', lang:'华语', c1:'#64748b', c2:'#94a3b8' },

  { id:'s07', title:'Static Bloom', artist:'Ivy Loops', album:'Study Room', duration:188, genre:'Lo-fi',
    moods:['专注','平静'],       scenes:['学习','加班'],       energy:25, tempo:70,  era:'2020s', lang:'纯音乐', c1:'#8b5cf6', c2:'#22d3ee' },

  { id:'s08', title:'长夜航线',   artist:'星野列车',    album:'远星',     duration:268, genre:'Post Rock',
    moods:['孤独','平静'],       scenes:['深夜','独处'],       energy:55, tempo:96,  era:'2010s', lang:'纯音乐', c1:'#0ea5e9', c2:'#1e293b' },

  { id:'s09', title:'夏日回信',   artist:'甜筒乐队',    album:'海风与汽水', duration:203, genre:'City Pop',
    moods:['元气','浪漫'],       scenes:['旅行','咖啡馆'],     energy:68, tempo:112, era:'2020s', lang:'华语', c1:'#fb7185', c2:'#fbbf24' },

  { id:'s10', title:'铁与骨',     artist:'ASHFALL',     album:'Iron Lung', duration:229, genre:'Metal',
    moods:['热血'],              scenes:['健身'],             energy:98, tempo:150, era:'2010s', lang:'英语', c1:'#dc2626', c2:'#111827' },

  { id:'s11', title:'Velvet Hours', artist:'Mellow Jane', album:'Late Lounge', duration:254, genre:'Jazz',
    moods:['浪漫','平静'],       scenes:['咖啡馆','睡前'],     energy:35, tempo:76,  era:'1990s', lang:'英语', c1:'#d97706', c2:'#78350f' },

  { id:'s12', title:'空调房里的海', artist:'咸鱼计划',  album:'室内气候', duration:236, genre:'Indie Rock',
    moods:['治愈','忧郁'],       scenes:['独处','雨天'],       energy:50, tempo:104, era:'2020s', lang:'华语', c1:'#06b6d4', c2:'#3b82f6' },

  { id:'s13', title:'逆风起跑',   artist:'破晓乐团',    album:'第一公里', duration:212, genre:'Pop Rock',
    moods:['热血','元气'],       scenes:['健身','通勤'],       energy:88, tempo:138, era:'2010s', lang:'华语', c1:'#f43f5e', c2:'#f59e0b' },

  { id:'s14', title:'失眠博物馆', artist:'陈屿',        album:'凌晨四点', duration:241, genre:'Bedroom Pop',
    moods:['深夜','孤独','忧郁'], scenes:['深夜','独处','睡前'], energy:28, tempo:68,  era:'2020s', lang:'华语', c1:'#6366f1', c2:'#312e81' },

  { id:'s15', title:'Solar Drift', artist:'Orbital Kid', album:'Weightless', duration:302, genre:'Ambient',
    moods:['平静','专注'],       scenes:['学习','睡前'],       energy:15, tempo:60,  era:'2020s', lang:'纯音乐', c1:'#0ea5e9', c2:'#14b8a6' },

  { id:'s16', title:'台北不下雪', artist:'苏念',        album:'潮汐来信', duration:225, genre:'R&B',
    moods:['浪漫','忧郁'],       scenes:['深夜','雨天'],       energy:42, tempo:88,  era:'2010s', lang:'华语', c1:'#a855f7', c2:'#ec4899' },

  { id:'s17', title:'一秒之后',   artist:'VOLT',        album:'Overdrive', duration:196, genre:'Future Bass',
    moods:['元气','热血'],       scenes:['派对','健身'],       energy:90, tempo:132, era:'2020s', lang:'英语', c1:'#f97316', c2:'#facc15' },

  { id:'s18', title:'老街咖啡',   artist:'白雾电台',    album:'慢速旅行', duration:218, genre:'Bossa Nova',
    moods:['平静','治愈'],       scenes:['咖啡馆','学习'],     energy:32, tempo:82,  era:'2010s', lang:'华语', c1:'#84cc16', c2:'#facc15' },

  { id:'s19', title:'Neon Alley', artist:'Neon Deer',   album:'Soft Static', duration:207, genre:'Synth Pop',
    moods:['元气','怀旧'],       scenes:['通勤','派对'],       energy:76, tempo:120, era:'2010s', lang:'英语', c1:'#06b6d4', c2:'#8b5cf6' },

  { id:'s20', title:'山与雾',     artist:'星野列车',    album:'远星',     duration:263, genre:'Folk',
    moods:['平静','治愈'],       scenes:['旅行','独处'],       energy:30, tempo:74,  era:'2010s', lang:'华语', c1:'#10b981', c2:'#64748b' },

  { id:'s21', title:'数据洪流',   artist:'VOLT',        album:'Grid',     duration:244, genre:'Techno',
    moods:['专注','热血'],       scenes:['加班','健身'],       energy:84, tempo:126, era:'2020s', lang:'纯音乐', c1:'#22d3ee', c2:'#1e40af' },

  { id:'s22', title:'慢速告别',   artist:'林昭',        album:'夜行记',   duration:257, genre:'Ballad',
    moods:['忧郁','怀旧','孤独'], scenes:['深夜','雨天'],       energy:26, tempo:66,  era:'2020s', lang:'华语', c1:'#94a3b8', c2:'#475569' },

  { id:'s23', title:'春日放映机', artist:'甜筒乐队',    album:'海风与汽水', duration:201, genre:'Indie Pop',
    moods:['治愈','浪漫'],       scenes:['旅行','咖啡馆'],     energy:58, tempo:108, era:'2020s', lang:'华语', c1:'#f472b6', c2:'#fcd34d' },

  { id:'s24', title:'Afterglow',  artist:'Mellow Jane', album:'Late Lounge', duration:239, genre:'Soul',
    moods:['浪漫','治愈'],       scenes:['睡前','咖啡馆'],     energy:44, tempo:90,  era:'2010s', lang:'英语', c1:'#f59e0b', c2:'#7c3aed' }
];

// 暴露到全局（供 ai.js / app.js 使用）
window.SONGS = SONGS;
