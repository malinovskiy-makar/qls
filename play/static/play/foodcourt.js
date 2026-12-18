/* «Фудкорт» в мини-аппе. Движок — точная копия play/foodcourt.py (сервер
   пересчитывает прибыль сам; согласованность сторожит test_foodcourt).
   Цвета — только токены DESIGN.md: бюджет покупателя — насыщенность
   акцента, фудтраки — акцент (ты), янтарь и графит (соперники). */
(function () {
  'use strict';
  // ---------- ДВИЖОК (менять только вместе с foodcourt.py) ----------
  var rng = function (s) { return function () { s |= 0; s = s + 0x6D2B79F5 | 0; var t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; };
  var ri = function (r, a, b) { return a + Math.floor(r() * (b - a + 1)); };
  var shuffle = function (r, a) { for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(r() * (i + 1)); var t = a[i]; a[i] = a[j]; a[j] = t; } return a; };
  var LOCS = ['Главная сцена', 'Аттракционы'];
  var EVENTS = [
    {k: 'rain', t: 'Начался дождь', d: 'Почти все у аттракционов ушли под навес к сцене.'},
    {k: 'meat', t: 'Подорожало мясо', d: 'Себестоимость бургера +2.'},
    {k: 'bus', t: 'Приехал автобус школьников', d: '12 человек с бюджетом 5 первыми идут к аттракционам.'},
    {k: 'tax', t: 'Налог с продаж', d: 'С каждого проданного бургера 1 монета уходит в бюджет города.'},
    {k: 'vip', t: 'VIP-гости', d: '6 человек с бюджетом 10 последними приходят к сцене.'}
  ];
  function crowd(r, n) {
    var levels = shuffle(r, [4, 5, 6, 7, 8, 9, 10]).slice(0, 3), left = n, groups = [];
    levels.forEach(function (b, i) {
      var c = i === 2 ? left : ri(r, 3, Math.max(3, left - 3 * (2 - i) - 3)); left -= c;
      var g = []; for (var k = 0; k < c; k++) g.push(b); groups.push(g);
    });
    return [].concat.apply([], shuffle(r, groups));
  }
  function scenario(seed) {
    var r = rng(seed * 7919 + 13), evs = shuffle(r, EVENTS.slice()).slice(0, 2), rounds = [];
    for (var i = 0; i < 3; i++) {
      var cost = 3, tax = 0, stage = crowd(r, ri(r, 16, 22)), attr = crowd(r, ri(r, 8, 14));
      var ev = i ? evs[i - 1] : null, k = ev ? ev.k : '';
      if (k === 'rain') { var m = Math.ceil(attr.length * 0.7); stage = stage.concat(attr.slice(0, m)); attr = attr.slice(m); }
      if (k === 'meat') cost = 5;
      if (k === 'bus') attr = [5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5].concat(attr);
      if (k === 'tax') tax = 1;
      if (k === 'vip') stage = stage.concat([10, 10, 10, 10, 10, 10]);
      rounds.push({cost: cost, tax: tax, ev: ev, buyers: [stage, attr]});
    }
    var styles = shuffle(r, ['dump', 'prem', 'nich', 'mid']).slice(0, 2);
    return {seed: seed, rounds: rounds, bots: styles.map(function (s, i) { return {id: 'b' + i, s: s, name: ['Бургер Бро', 'Гриль Сити'][i]}; })};
  }
  var D = function (bs, p) { return bs.filter(function (b) { return b >= p; }).length; };
  function monoPrice(bs, c) { var best = c + 1, v = -1; for (var p = c + 1; p <= 11; p++) { var x = (p - c) * D(bs, p); if (x > v) { v = x; best = p; } } return best; }
  function botMove(bot, rd, seed, ri_) {
    var r = rng(seed * 31 + ri_ * 101 + bot.id.charCodeAt(1));
    var big = rd.buyers[0].length >= rd.buyers[1].length ? 0 : 1, c = rd.cost + rd.tax, loc = big, p, q;
    var bs = function () { return rd.buyers[loc]; };
    if (bot.s === 'dump') { p = c + 1 + ri(r, 0, 1); q = Math.min(15, Math.round(D(bs(), p) * 0.75)); }
    if (bot.s === 'prem') { p = Math.min(10, monoPrice(bs(), c) + 1); q = Math.max(2, D(bs(), p)); }
    if (bot.s === 'nich') { loc = 1 - big; p = monoPrice(bs(), c); q = D(bs(), p); }
    if (bot.s === 'mid') { p = Math.max(c + 1, monoPrice(bs(), c) - 1); q = Math.min(15, Math.round(D(bs(), p) * 0.6)); }
    return {id: bot.id, loc: loc, p: p, q: Math.max(0, Math.min(15, q))};
  }
  function sell(rd, moves) {
    var st = {}, log = [[], []];
    moves.forEach(function (m) { st[m.id] = {sold: 0, left: m.q}; });
    [0, 1].forEach(function (L) {
      var here = moves.filter(function (m) { return m.loc === L; });
      rd.buyers[L].forEach(function (b) {
        var ok = here.filter(function (m) { return st[m.id].left > 0 && m.p <= b; });
        if (!ok.length) { log[L].push(null); return; }
        var minP = Math.min.apply(null, ok.map(function (m) { return m.p; }));
        var pick = ok.filter(function (m) { return m.p === minP; }).sort(function (x, y) { return st[x.id].sold - st[y.id].sold; })[0];
        st[pick.id].sold++; st[pick.id].left--; log[L].push(pick.id);
      });
    });
    var res = {};
    moves.forEach(function (m) { res[m.id] = {id: m.id, loc: m.loc, p: m.p, q: m.q, sold: st[m.id].sold, profit: st[m.id].sold * (m.p - rd.tax) - rd.cost * m.q}; });
    return {res: res, log: log};
  }
  function bestReply(rd, bots) {
    var best = null;
    for (var loc = 0; loc < 2; loc++) for (var p = 1; p <= 12; p++) for (var q = 0; q <= 15; q++) {
      var v = sell(rd, [{id: 'me', loc: loc, p: p, q: q}].concat(bots)).res.me.profit;
      if (!best || v > best.v) best = {loc: loc, p: p, q: q, v: v};
    }
    return best;
  }
  window.wecoFoodcourt = {scenario: scenario, botMove: botMove, sell: sell};
  var root = document.getElementById('fc-app');
  if (!root) return;

  // ---------- ИНТЕРФЕЙС ----------
  var cfg = JSON.parse(document.getElementById('fc-cfg').textContent);
  var esc = function (s) { return String(s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); };
  var COL = {me: 'var(--accent)', b0: 'var(--amber)', b1: 'var(--text2)'};
  var budCol = function (b) { return 'color-mix(in srgb, var(--accent) ' + (25 + (b - 4) * 12) + '%, var(--text3))'; };
  var S, G, fast = false;
  var coin = '<span class="fc-coin" aria-hidden="true"></span>';
  var names = function () { var n = {me: 'Ты'}; G.bots.forEach(function (b) { n[b.id] = b.name; }); return n; };
  var tot = function (id) { return S.hist.slice(0, S.phase === 'reveal' ? S.round : 3).reduce(function (a, h) { return a + h.res[id].profit; }, 0); };
  var haptic = function (k) { if (window.wecoTg) window.wecoTg.haptic(k); };

  function truck(id, m, extra) {
    var c = COL[id], left = S.phase === 'result' ? m.q - m.sold : m.q;
    return '<div class="fc-t ' + (extra || '') + '" id="t-' + id + '"><span class="fc-tag">' + m.p + '</span>' +
      '<svg viewBox="0 0 92 62" aria-hidden="true"><rect x="6" y="18" width="70" height="34" rx="6" fill="var(--surface)" stroke="' + c + '" stroke-width="2"/>' +
      '<rect x="6" y="38" width="70" height="14" rx="4" fill="' + c + '"/><path d="M2 12h78l-6 12H8z" fill="' + c + '"/>' +
      '<rect x="76" y="28" width="12" height="24" rx="3" fill="' + c + '"/><circle cx="22" cy="54" r="6" fill="var(--text)"/><circle cx="68" cy="54" r="6" fill="var(--text)"/></svg>' +
      '<span class="fc-st" id="s-' + id + '">' + (left ? left + ' шт' : 'всё!') + '</span>' + esc(names()[id]) + '</div>';
  }
  function queue(L, rd) {
    var lg = S.phase === 'result' ? S.hist[S.round].log[L] : null;
    return rd.buyers[L].map(function (b, i) {
      return '<span class="fc-b ' + (lg ? (lg[i] ? 'gone' : 'left') : '') + '" id="q' + L + '-' + i + '" style="--c:' + budCol(b) + '" title="бюджет ' + b + '"></span>';
    }).join('');
  }
  function legend(bs) {
    var g = {}; bs.forEach(function (b) { g[b] = (g[b] || 0) + 1; });
    return Object.keys(g).sort(function (a, b) { return b - a; }).map(function (b) { return '<span style="--c:' + budCol(+b) + '"><i></i>' + g[b] + ' × до ' + b + '</span>'; }).join('');
  }
  function mapHTML(rd, showBots, moves) {
    var ev = rd.ev ? '<div class="fc-event"><b>' + rd.ev.t + '.</b> ' + rd.ev.d + '</div>' : '';
    return '<div class="fc-map">' + ev + [0, 1].map(function (L) {
      return '<button type="button" class="fc-loc ' + (S.phase === 'decide' && S.me.loc === L ? 'sel' : '') + '" data-loc="' + L + '"' + (S.phase === 'decide' ? '' : ' tabindex="-1"') + ' aria-pressed="' + (S.me.loc === L) + '">' +
        '<b class="fc-lh">' + LOCS[L] + '</b><span class="pl-muted">' + rd.buyers[L].length + ' покупателей, слева направо — порядок прихода</span>' +
        '<span class="fc-q">' + queue(L, rd) + '</span><span class="fc-legend">' + legend(rd.buyers[L]) + '</span>' +
        '<span class="fc-trucks">' + moves.filter(function (m) { return m.loc === L && (showBots || m.id === 'me'); }).map(function (m) {
          return truck(m.id, m, S.phase === 'decide' ? 'ghost' : (S.phase === 'result' && m.q === m.sold ? 'closed' : ''));
        }).join('') + '</span></button>';
    }).join('') + '</div>';
  }
  function top() {
    return '<div class="fc-top"><span class="pl-muted">Фестиваль ' + S.seed + (cfg.daily && S.seed === cfg.daily ? ' · фестиваль дня' : '') + '</span><span class="fc-pill">Раунд ' + (S.round + 1) + ' из 3</span><span class="fc-pill">' + tot('me') + coin + '</span></div>';
  }
  function render() {
    if (S.phase === 'start') return renderStart();
    G = scenario(S.seed);
    if (S.phase === 'final') return renderFinal();
    var rd = G.rounds[S.round];
    if (S.phase === 'decide') {
      var m = S.me, c = rd.cost * m.q, all = m.q * (m.p - rd.tax) - c;
      root.innerHTML = top() + mapHTML(rd, false, [{id: 'me', loc: m.loc, p: m.p, q: m.q}]) + '<div class="pl-card fc-panel">' +
        '<div class="fc-row"><span>Где открываемся? <b>' + LOCS[m.loc] + '</b><br><span class="pl-muted">Нажми на место на карте</span></span></div>' +
        '<div class="fc-row"><span>Закупить бургеров<br><span class="pl-muted">по ' + rd.cost + ' за штуку, непроданное пропадёт</span></span><span class="fc-step"><button type="button" class="pl-btn ghost" data-d="q-1" aria-label="Меньше">−</button><output aria-live="polite">' + m.q + '</output><button type="button" class="pl-btn ghost" data-d="q1" aria-label="Больше">+</button></span></div>' +
        '<div class="fc-row"><span>Цена бургера' + (rd.tax ? '<br><span class="pl-muted">1 монета с продажи — налог</span>' : '') + '</span><span class="fc-step"><button type="button" class="pl-btn ghost" data-d="p-1" aria-label="Дешевле">−</button><output aria-live="polite">' + m.p + '</output><button type="button" class="pl-btn ghost" data-d="p1" aria-label="Дороже">+</button></span></div>' +
        '<div class="pl-muted">Закупка <b>' + c + '</b>' + coin + ' · если продашь всё: <b>' + (all >= 0 ? '+' : '') + all + '</b>' + coin + '</div>' +
        '<button type="button" class="pl-btn" id="go" style="width:100%">Открыться</button></div>';
      root.querySelectorAll('.fc-loc').forEach(function (e) { e.onclick = function () { S.me.loc = +e.dataset.loc; haptic('select'); render(); }; });
      root.querySelectorAll('[data-d]').forEach(function (b) {
        b.onclick = function () { var k = b.dataset.d[0], d = +b.dataset.d.slice(1); S.me[k] = Math.max(k === 'p' ? 1 : 0, Math.min(k === 'p' ? 12 : 15, S.me[k] + d)); haptic('select'); render(); };
      });
      root.querySelector('#go').onclick = reveal;
      return;
    }
    var h = S.hist[S.round], moves = Object.keys(h.res).map(function (k) { return h.res[k]; });
    root.innerHTML = top() + mapHTML(rd, true, moves) + '<div class="pl-card fc-panel" id="res">' + (S.phase === 'reveal' ? '<button type="button" class="pl-btn ghost" id="skip">Быстрее</button>' : resultHTML(h)) + '</div>';
    if (S.phase === 'reveal') { root.querySelector('#skip').onclick = function () { fast = true; }; animate(h); } else bindResult(h);
  }
  function reveal() {
    var rd = G.rounds[S.round], bots = G.bots.map(function (b) { return botMove(b, rd, S.seed, S.round); });
    var out = sell(rd, [{id: 'me', loc: S.me.loc, p: S.me.p, q: S.me.q}].concat(bots));
    S.hist[S.round] = {res: out.res, log: out.log, best: bestReply(rd, bots)};
    S.dec[S.round] = {loc: S.me.loc, p: S.me.p, q: S.me.q};
    S.phase = 'reveal'; fast = window.matchMedia('(prefers-reduced-motion: reduce)').matches; render();
  }
  function animate(h) {
    var left = {}; Object.keys(h.res).forEach(function (k) { left[k] = h.res[k].q; });
    var n = Math.max(h.log[0].length, h.log[1].length), i = 0;
    var step = Math.min(120, Math.floor(2500 / Math.max(1, n)));  // весь раунд — не дольше ~2,5 с
    var tick = function () {
      if (i >= n) { setTimeout(function () { S.phase = 'result'; render(); }, fast ? 0 : 300); return; }
      [0, 1].forEach(function (L) {
        var who = h.log[L][i], el = document.getElementById('q' + L + '-' + i); if (!el) return;
        if (!who) { el.classList.add('left'); return; }
        var t = document.getElementById('t-' + who), a = el.getBoundingClientRect(), b = t.getBoundingClientRect();
        el.style.transform = 'translate(' + (b.left + b.width / 2 - a.left - 8) + 'px,' + (b.top + 20 - a.top) + 'px) scale(.6)';
        setTimeout(function () { el.classList.add('gone'); }, fast ? 0 : 200);
        left[who]--; document.getElementById('s-' + who).textContent = left[who] ? left[who] + ' шт' : 'всё!';
        if (!left[who]) t.classList.add('closed');
      });
      i++; setTimeout(tick, fast ? 0 : step);
    };
    setTimeout(tick, fast ? 0 : 200);
  }
  function table(rows) {
    return '<table class="pl-table"><thead><tr><th>Фудтрак</th><th>Место</th><th>Цена</th><th>Продал</th><th>Прибыль</th></tr></thead><tbody>' + rows.map(function (m) {
      return '<tr class="' + (m.id === 'me' ? 'me' : '') + '"><td>' + esc(names()[m.id]) + '</td><td>' + (m.loc ? 'Аттракц.' : 'Сцена') + '</td><td>' + m.p + '</td><td>' + m.sold + '/' + m.q + '</td><td>' + (m.profit > 0 ? '+' : '') + m.profit + '</td></tr>';
    }).join('') + '</tbody></table>';
  }
  function resultHTML(h) {
    var me = h.res.me, rows = Object.keys(h.res).map(function (k) { return h.res[k]; }).sort(function (a, b) { return b.profit - a.profit; });
    var place = rows.findIndex(function (m) { return m.id === 'me'; }) + 1;
    return '<p class="fc-big">' + (me.profit >= 0 ? '+' : '') + me.profit + coin + ' · ' + place + ' место</p>' + table(rows) +
      '<div class="pl-note" id="hint" hidden></div><div class="pl-row"><button type="button" class="pl-btn ghost" id="why">Что можно было лучше?</button><button type="button" class="pl-btn" id="next">' + (S.round < 2 ? 'Следующий раунд' : 'Итоги фестиваля') + '</button></div>';
  }
  function bindResult(h) {
    haptic(h.res.me.profit > 0 ? 'success' : 'warning');
    root.querySelector('#why').onclick = function () {
      var b = h.best, me = h.res.me, el = root.querySelector('#hint'); el.hidden = false;
      el.innerHTML = b.v <= me.profit ? 'Лучше было не сделать: при таких соперниках твой ход оптимален.' :
        'Против этих же соперников лучший ход: <b>' + LOCS[b.loc] + '</b>, цена <b>' + b.p + '</b>, закупка <b>' + b.q + '</b> → <b>+' + b.v + '</b>' + coin + ' вместо ' + me.profit + '.';
    };
    root.querySelector('#next').onclick = function () { if (S.round < 2) { S.round++; S.phase = 'decide'; } else S.phase = 'final'; render(); };
  }
  function renderFinal() {
    var ids = ['me'].concat(G.bots.map(function (b) { return b.id; })).map(function (id) { return {id: id, t: tot(id)}; }).sort(function (a, b) { return b.t - a.t; });
    var won = ids[0].id === 'me', mine = tot('me');
    var vs = cfg.against ? '<p class="fc-big">' + (mine > cfg.against.total ? 'Ты обошёл ' : mine === cfg.against.total ? 'Ничья с ' : 'Не хватило до ') + esc(cfg.against.name) + ': ' + mine + ' против ' + cfg.against.total + '</p>' : '';
    root.innerHTML = '<div class="pl-card"><h2 class="fc-h2">' + (won ? 'Ты выиграл фестиваль' : 'Фестиваль за ' + esc(names()[ids[0].id])) + '</h2>' + vs +
      '<table class="pl-table"><thead><tr><th>Фудтрак</th><th>Прибыль за 3 раунда</th></tr></thead><tbody>' + ids.map(function (x, i) {
        return '<tr class="' + (x.id === 'me' ? 'me' : '') + '"><td>' + (i + 1) + '. ' + esc(names()[x.id]) + '</td><td>' + x.t + '</td></tr>';
      }).join('') + '</tbody></table><div id="fc-save" class="pl-muted" style="margin:12px 0">Сохраняем результат…</div>' +
      '<div class="pl-row"><button type="button" class="pl-btn ghost" id="again">Переиграть этот</button><button type="button" class="pl-btn" id="new">Новый фестиваль</button></div></div>';
    root.querySelector('#again').onclick = function () { start(S.seed); };
    root.querySelector('#new').onclick = function () { start(newSeed()); };
    haptic(won ? 'success' : 'warning');
    save();
  }
  function save() {
    var box = document.getElementById('fc-save');
    fetch(cfg.save_url, {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': cfg.csrf},
      body: JSON.stringify({seed: S.seed, decisions: S.dec, against: cfg.against ? cfg.against.code : ''})})
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (d) {
        var html = '';
        if (d.board && d.board.length) {
          html += '<b>Таблица фестиваля ' + S.seed + '</b><table class="pl-table">' + d.board.map(function (r) {
            return '<tr class="' + (r.me ? 'me' : '') + '"><td>' + r.place + '. ' + esc(r.name) + '</td><td>' + r.total + '</td></tr>';
          }).join('') + '</table>';
        }
        if (!d.ranked) html += '<p>Чтобы попасть в таблицу, нужен аккаунт: <a href="' + cfg.login_url + '">войти</a> или <a href="' + cfg.register_url + '">создать</a>.</p>';
        html += '<p style="margin:10px 0 6px">Вызови друга на этот же фестиваль: те же покупатели и соперники, кто заработает больше?</p>' +
          '<div class="pl-row"><a class="pl-btn" href="' + esc(d.tg_share) + '">' + 'Отправить в Telegram</a><button type="button" class="pl-btn ghost" id="fc-copy">Скопировать ссылку</button></div>';
        box.innerHTML = html;
        box.className = '';
        var cp = document.getElementById('fc-copy');
        cp.onclick = function () { (navigator.clipboard ? navigator.clipboard.writeText(d.link) : Promise.reject()).then(function () { cp.textContent = 'Скопировано'; }, function () { prompt('Ссылка', d.link); }); };
      })
      .catch(function () { box.textContent = 'Не получилось сохранить результат. Игра от этого не пострадала.'; });
  }
  var newSeed = function () { return 10000 + Math.floor(Math.random() * 90000); };
  function start(seed) { S = {phase: 'decide', seed: seed, round: 0, me: {loc: 0, p: 7, q: 10}, hist: [], dec: []}; render(); window.scrollTo(0, 0); }
  function renderStart() {
    root.innerHTML = '<p class="pl-lead">Фестиваль, два места и три раунда. Выбери, где встать, сколько закупить и почём продавать. Покупатели идут к тому, кто дешевле, пока у него не кончатся бургеры.</p>' +
      (cfg.against ? '<div class="pl-note"><b>' + esc(cfg.against.name) + '</b> заработал на этом фестивале <b>' + cfg.against.total + '</b>' + coin + '. Обгонишь?</div>' : '') +
      '<button type="button" class="pl-btn" id="play" style="width:100%">' + (cfg.against ? 'Принять вызов' : 'Фестиваль дня') + '</button>' +
      (cfg.against ? '' : '<button type="button" class="pl-btn ghost" id="rnd" style="width:100%;margin-top:10px">Случайный фестиваль</button>');
    root.querySelector('#play').onclick = function () { start(cfg.seed); };
    var r = root.querySelector('#rnd'); if (r) r.onclick = function () { start(newSeed()); };
  }
  S = {phase: 'start'}; render();
})();
