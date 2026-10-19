// The Anime Scout + AniMap. Data comes from build_recs.py (docs/data/*.json).

var anime = [];      // one object per anime, sorted by members (most popular first)
var recs = [];       // recs[i] = [j, score, fans, j, score, fans, ...] nearest neighbours of anime i
var meta = {};
var stats = null;
var picks = [];      // indexes into anime
var byMal = {};
var shown = window.innerWidth < 560 ? 12 : 24;

var TYPES = ['TV', 'Movie', 'OVA', 'ONA', 'Special', 'TV Special'];
var typesOn = {};
TYPES.forEach(function (t) { typesOn[t] = true; });

function $(id) { return document.getElementById(id); }

function esc(s) {
  return String(s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function fmt(n) { return n.toLocaleString('en-US'); }

function short(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace('.0', '') + 'M';
  if (n >= 1e3) return Math.round(n / 1e3) + 'k';
  return String(n);
}

function words(s) {
  return s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
}

// ---------- theme ----------

function currentTheme() {
  var t = document.documentElement.getAttribute('data-theme');
  if (t) return t;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

$('theme').addEventListener('click', function () {
  var next = currentTheme() === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  try { localStorage.setItem('theme', next); } catch (e) {}
});

// ---------- loading ----------

function loadJSON(path) {
  return fetch(path).then(function (r) {
    if (!r.ok) throw new Error(path + ' ' + r.status);
    return r.json();
  });
}

Promise.all([loadJSON('data/anime.json'), loadJSON('data/recs.json'), loadJSON('data/stats.json')])
  .then(function (res) {
    meta = res[0];
    recs = res[1];
    stats = res[2];
    meta.rows.forEach(function (row, i) {
      var a = {};
      meta.cols.forEach(function (c, k) { a[c] = row[k]; });
      a.i = i;
      a.main = a.english ? 2 : 1;
      a.keys = [a.title, a.english].filter(Boolean).concat(a.alt ? a.alt.split(' | ') : []).map(words);
      a.squash = a.keys.map(function (k) { return k.replace(/ /g, ''); });
      anime.push(a);
      byMal[a.mal_id] = i;
    });
    showStats();
    setupFilters();
    readPicksFromUrl();
    renderPicks();
    renderResults();
    setupMap();
  })
  .catch(function (e) {
    console.error(e);
    $('empty').innerHTML = '<p><b>Could not load the data.</b></p><p class="muted">Try refreshing the page.</p>';
  });

function showStats() {
  $('s-anime').textContent = fmt(stats.anime);
  $('s-ratings').textContent = short(stats.ratings);
  $('s-users').textContent = 'from ' + fmt(stats.users) + ' MAL users';
  // the headline number uses the site's default settings: 3 picks, sequels hidden, one per franchise
  var ev = stats.eval['3_picks'];
  $('s-hit').textContent = Math.round(ev.hybrid_one_per_franchise.new.hit_rate * 100) + '%';
  $('s-hit-sub').textContent = 'vs ' + Math.round(ev.popularity_one_per_franchise.new.hit_rate * 100) + '% for just "most popular"';
  $('s-groups').textContent = meta.groups.length;

  var names = { popularity: 'Most popular (baseline)', content: 'Content only', old_collaborative: 'Old Scout (2021 method)',
    collaborative: 'Ratings only', hybrid: 'Hybrid', hybrid_one_per_franchise: 'Hybrid, one per franchise' };
  var body = '';
  ['popularity', 'content', 'old_collaborative', 'collaborative', 'hybrid', 'hybrid_one_per_franchise'].forEach(function (m) {
    body += '<tr' + (m === 'hybrid_one_per_franchise' ? ' class="best"' : '') + '><td>' + names[m] + '</td>' +
      '<td class="num">' + (Math.round(ev[m].all.hit_rate * 1000) / 10).toFixed(1) + '%</td>' +
      '<td class="num">' + (Math.round(ev[m].new.hit_rate * 1000) / 10).toFixed(1) + '%</td></tr>';
  });
  document.querySelector('#eval tbody').innerHTML = body;
  $('eval-note').textContent = fmt(ev.hybrid.all.users) + ' test users, ' + stats.k + ' neighbours per anime. ' +
    'Weights: content ' + stats.weights[0] + ', ratings ' + stats.weights[1] + ', quality ' + stats.weights[2] + '.';
}

// ---------- images ----------

function imgUrl(a, small) {
  if (!a.img) return '';
  if (a.img.indexOf('http') === 0) return a.img;
  return meta.img_prefix + (small ? a.img.replace('.jpg', 't.jpg') : a.img);
}

function initials(a) {
  return esc(a.title.replace(/[^A-Za-z0-9 ]/g, '').split(' ').filter(Boolean).slice(0, 2).map(function (w) { return w[0]; }).join('').toUpperCase() || '?');
}

function imgTag(a, small, cls) {
  var url = imgUrl(a, small);
  var fb = '<span class="' + (cls || 'fallback') + '">' + initials(a) + '</span>';
  if (!url) return fb;
  return '<img src="' + esc(url) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="broken(this)" data-fb="' + esc(initials(a)) + '" data-cls="' + (cls || 'fallback') + '">';
}

function broken(img) {
  var span = document.createElement('span');
  span.className = img.getAttribute('data-cls');
  span.textContent = img.getAttribute('data-fb');
  img.replaceWith(span);
}

function metaLine(a) {
  var bits = [];
  if (a.year) bits.push((a.season ? a.season + ' ' : '') + a.year);
  bits.push(a.type);
  if (a.episodes && a.type !== 'Movie') bits.push(a.episodes + ' ep');
  return bits.join(' · ');
}

// ---------- search ----------

var q = $('q');
var suggest = $('suggest');
var hits = [];
var active = -1;

function search(text) {
  var w = words(text);
  if (!w) return [];
  var sq = w.replace(/ /g, '');
  var found = [];
  for (var i = 0; i < anime.length && found.length < 400; i++) {
    var a = anime[i];
    var rank = 9;
    for (var k = 0; k < a.keys.length; k++) {
      var key = a.keys[k];
      // an exact title match wins, an exact match on an alternative title counts as a normal one
      if (key === w) rank = Math.min(rank, k < a.main ? 0 : 1);
      else if (key.indexOf(w) === 0) rank = Math.min(rank, 1);
      else if (key.indexOf(' ' + w) >= 0) rank = Math.min(rank, 2);
      else if (a.squash[k].indexOf(sq) >= 0) rank = Math.min(rank, 3);
    }
    if (rank < 9) found.push([rank, i]);
  }
  // best match first, then the most popular (anime is already sorted by members)
  found.sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; });
  return found.slice(0, 8).map(function (f) { return f[1]; });
}

function renderSuggest() {
  if (!q.value.trim()) {
    suggest.hidden = true;
    q.setAttribute('aria-expanded', 'false');
    return;
  }
  if (!hits.length) {
    suggest.innerHTML = '<li class="none">No anime found. Try the Japanese title, or a shorter part of the name.</li>';
  } else {
    suggest.innerHTML = hits.map(function (i, k) {
      var a = anime[i];
      var picked = picks.indexOf(i) >= 0;
      return '<li role="option" data-i="' + i + '" class="' + (k === active ? 'on' : '') + '" aria-selected="' + (k === active) + '">' +
        imgTag(a, true, 'thumb') +
        '<div><div class="s-title">' + esc(a.title) + (picked ? ' <span class="tag">added</span>' : '') + '</div>' +
        '<div class="s-sub">' + (a.english ? esc(a.english) + ' · ' : '') + esc(metaLine(a)) + '</div></div></li>';
    }).join('');
  }
  suggest.hidden = false;
  q.setAttribute('aria-expanded', 'true');
}

q.addEventListener('input', function () {
  hits = search(q.value);
  active = hits.length ? 0 : -1;
  renderSuggest();
});

q.addEventListener('keydown', function (e) {
  if (e.key === 'ArrowDown' && hits.length) {
    active = (active + 1) % hits.length;
    renderSuggest();
    e.preventDefault();
  } else if (e.key === 'ArrowUp' && hits.length) {
    active = (active - 1 + hits.length) % hits.length;
    renderSuggest();
    e.preventDefault();
  } else if (e.key === 'Enter' && active >= 0) {
    choose(hits[active]);
    e.preventDefault();
  } else if (e.key === 'Escape') {
    suggest.hidden = true;
  }
});

suggest.addEventListener('mousedown', function (e) {
  var li = e.target.closest('li[data-i]');
  if (li) {
    e.preventDefault();
    choose(+li.getAttribute('data-i'));
  }
});

q.addEventListener('blur', function () { setTimeout(function () { suggest.hidden = true; }, 100); });
q.addEventListener('focus', function () { if (q.value.trim()) renderSuggest(); });

function choose(i) {
  addPick(i);
  q.value = '';
  hits = [];
  renderSuggest();
  q.focus();
}

// ---------- picks ----------

function addPick(i) {
  if (picks.indexOf(i) < 0) picks.push(i);
  shown = window.innerWidth < 560 ? 12 : 24;
  update();
}

function removePick(i) {
  picks = picks.filter(function (p) { return p !== i; });
  update();
}

function update() {
  renderPicks();
  renderResults();
  writePicksToUrl();
  if (mapState.ready) renderMap();
}

function renderPicks() {
  var html = picks.map(function (i) {
    var a = anime[i];
    return '<span class="chip">' + imgTag(a, true, 'thumb') + '<span>' + esc(a.title) + '</span>' +
      '<button type="button" data-remove="' + i + '" aria-label="Remove ' + esc(a.title) + '">×</button></span>';
  }).join('');
  if (picks.length > 1) html += '<button type="button" class="chip clear" id="clear">Clear all</button>';
  $('picks').innerHTML = html;
  $('try').hidden = picks.length > 0;
}

$('picks').addEventListener('click', function (e) {
  var b = e.target.closest('[data-remove]');
  if (b) removePick(+b.getAttribute('data-remove'));
  if (e.target.id === 'clear') {
    picks = [];
    update();
  }
});

$('try').addEventListener('click', function (e) {
  var b = e.target.closest('[data-try]');
  if (!b) return;
  picks = b.getAttribute('data-try').split(',').map(function (m) { return byMal[m]; }).filter(function (i) { return i !== undefined; });
  update();
});

function readPicksFromUrl() {
  var p = new URLSearchParams(location.search).get('picks');
  if (!p) return;
  picks = p.split(',').map(function (m) { return byMal[m]; }).filter(function (i) { return i !== undefined; });
}

function writePicksToUrl() {
  var params = new URLSearchParams(location.search);
  if (picks.length) params.set('picks', picks.map(function (i) { return anime[i].mal_id; }).join(','));
  else params.delete('picks');
  var s = params.toString();
  history.replaceState(null, '', location.pathname + (s ? '?' + s : '') + location.hash);
}

// ---------- filters ----------

var yearMin = $('year-min');
var yearMax = $('year-max');
var minScore = $('min-score');

function setupFilters() {
  var years = anime.map(function (a) { return a.year; }).filter(Boolean);
  var lo = Math.min.apply(null, years);
  var hi = Math.max.apply(null, years);
  [yearMin, yearMax].forEach(function (el) { el.min = lo; el.max = hi; el.step = 1; });
  yearMin.value = lo;
  yearMax.value = hi;

  $('types').innerHTML = TYPES.map(function (t) {
    return '<button type="button" class="pill on" data-type="' + t + '" aria-pressed="true">' + t + '</button>';
  }).join('');
  $('types').addEventListener('click', function (e) {
    var b = e.target.closest('[data-type]');
    if (!b) return;
    var t = b.getAttribute('data-type');
    typesOn[t] = !typesOn[t];
    b.classList.toggle('on', typesOn[t]);
    b.setAttribute('aria-pressed', typesOn[t]);
    renderResults();
  });

  var fill = document.createElement('span');
  fill.className = 'fill';
  document.querySelector('.range2').appendChild(fill);

  function onRange(e) {
    if (+yearMin.value > +yearMax.value) {
      if (e && e.target === yearMin) yearMax.value = yearMin.value;
      else yearMin.value = yearMax.value;
    }
    $('year-out').textContent = yearMin.value + ' – ' + yearMax.value;
    $('score-out').textContent = (+minScore.value).toFixed(1) + '+';
    var span = hi - lo;
    fill.style.left = ((yearMin.value - lo) / span * 100) + '%';
    fill.style.right = ((hi - yearMax.value) / span * 100) + '%';
  }
  [yearMin, yearMax, minScore].forEach(function (el) {
    el.addEventListener('input', function (e) { onRange(e); renderResults(); });
  });
  $('no-sequels').addEventListener('change', renderResults);
  $('one-each').addEventListener('change', renderResults);
  onRange();
}

function passes(a, pickFranchises) {
  if (!typesOn[a.type]) return false;
  if (a.year && (a.year < +yearMin.value || a.year > +yearMax.value)) return false;
  if (a.score === null ? +minScore.value > 5 : a.score < +minScore.value) return false;
  if ($('no-sequels').checked && pickFranchises[a.franchise]) return false;
  return true;
}

// ---------- recommendations ----------

function recommend() {
  var total = {};
  var best = {};
  var isPick = {};
  picks.forEach(function (p) { isPick[p] = true; });

  // add up each pick's neighbour scores
  picks.forEach(function (p) {
    var r = recs[p];
    for (var k = 0; k < r.length; k += 3) {
      var j = r[k], s = r[k + 1];
      if (isPick[j]) continue;
      total[j] = (total[j] || 0) + s;
      if (!best[j] || s > best[j].s) best[j] = { p: p, s: s, fans: r[k + 2] };
    }
  });

  // neighbours of neighbours, only used to fill up the list when the filters are strict
  var far = {};
  var farBest = {};
  Object.keys(best).forEach(function (j) {
    var r = recs[j];
    for (var k = 0; k < r.length; k += 3) {
      var n = r[k];
      if (isPick[n] || total[n] !== undefined) continue;
      var s = best[j].s * r[k + 1] / 1000;
      far[n] = (far[n] || 0) + s;
      if (!farBest[n] || s > farBest[n].s) farBest[n] = { p: best[j].p, via: +j, s: s, fans: 0 };
    }
  });

  var pickFranchises = {};
  picks.forEach(function (p) { pickFranchises[anime[p].franchise] = true; });

  function ranked(scores, why) {
    return Object.keys(scores).map(Number)
      .filter(function (j) { return passes(anime[j], pickFranchises); })
      .sort(function (x, y) { return scores[y] - scores[x] || x - y; })
      .map(function (j) { return { i: j, why: why[j] }; });
  }

  var list = ranked(total, best).concat(ranked(far, farBest));
  if ($('one-each').checked) {
    var seen = {};
    list = list.filter(function (item) {
      var f = anime[item.i].franchise;
      if (seen[f]) return false;
      seen[f] = true;
      return true;
    });
  }
  return list;
}

function reason(a, why) {
  var p = anime[why.p];
  var tags = [];
  a.genres.forEach(function (g) { if (p.genres.indexOf(g) >= 0) tags.push(meta.genres[g]); });
  a.themes.forEach(function (t) { if (p.themes.indexOf(t) >= 0) tags.push(meta.themes[t]); });
  if (a.demographic !== null && a.demographic === p.demographic) tags.push(meta.demographics[a.demographic]);
  var studio = a.studios.filter(function (s) { return p.studios.indexOf(s) >= 0; })[0];
  var html = 'Because you liked <b>' + esc(p.title) + '</b>';
  if (why.via !== undefined) html += ', via <b>' + esc(anime[why.via].title) + '</b>';
  html += '<br>';
  tags.slice(0, 3).forEach(function (t) { html += '<span class="tag">' + esc(t) + '</span>'; });
  if (studio !== undefined) html += '<span class="tag">' + esc(meta.studios[studio]) + '</span>';
  if (why.fans) html += '<span class="tag fans">same fans</span>';
  return html;
}

function card(item) {
  var a = anime[item.i];
  var url = 'https://myanimelist.net/anime/' + a.mal_id;
  var score = a.score ? '<span class="score' + (a.score >= 8 ? ' hi' : '') + '">★ ' + a.score.toFixed(2) + '</span>' : '';
  return '<article class="card rec">' +
    '<a class="poster" href="' + url + '" target="_blank" rel="noopener" aria-label="' + esc(a.title) + ' on MyAnimeList">' + imgTag(a) + score + '</a>' +
    '<button class="add" type="button" data-add="' + a.i + '" title="Add to my picks" aria-label="Add ' + esc(a.title) + ' to my picks">+</button>' +
    '<div class="rec-body">' +
    '<a class="rec-title" href="' + url + '" target="_blank" rel="noopener">' + esc(a.english || a.title) + '</a>' +
    (a.english ? '<div class="rec-sub">' + esc(a.title) + '</div>' : '') +
    '<div class="rec-meta">' + esc(metaLine(a)) + '</div>' +
    '<div class="why">' + reason(a, item.why) + '</div>' +
    '</div></article>';
}

function renderResults() {
  if (!anime.length) return;
  var empty = $('empty');
  if (!picks.length) {
    $('results').innerHTML = '';
    $('results-head').hidden = true;
    $('more').hidden = true;
    empty.hidden = false;
    empty.innerHTML = '<div class="empty-art" aria-hidden="true">( ◕ ‿ ◕ )</div><p><b>Your list is empty.</b></p>' +
      '<p class="muted">Search for an anime above and add it to get recommendations.</p>';
    return;
  }
  var list = recommend();
  $('results-head').hidden = false;
  $('results-title').textContent = 'If you liked ' + (picks.length === 1 ? anime[picks[0]].title : 'these ' + picks.length) + ', you may also like';
  $('results-count').textContent = list.length ? Math.min(shown, list.length) + ' of ' + list.length : '';
  $('results').innerHTML = list.slice(0, shown).map(card).join('');
  $('more').hidden = list.length <= shown;
  empty.hidden = list.length > 0;
  if (!list.length) {
    empty.innerHTML = '<div class="empty-art" aria-hidden="true">( ˘ ･ ˘ )</div><p><b>Nothing matches these filters.</b></p>' +
      '<p class="muted">Try a wider year range, a lower minimum score or more types.</p>';
  }
}

$('more').addEventListener('click', function () {
  shown += window.innerWidth < 560 ? 12 : 24;
  renderResults();
});

$('results').addEventListener('click', function (e) {
  var b = e.target.closest('[data-add]');
  if (b) addPick(+b.getAttribute('data-add'));
});

// ---------- AniMap ----------

var mapState = { by: 'group', node: null, ready: false, type: '', era: '' };

function setupMap() {
  var sel = $('map-type');
  TYPES.forEach(function (t) { sel.innerHTML += '<option>' + t + '</option>'; });
  sel.addEventListener('change', function () { mapState.type = sel.value; renderMap(); });
  $('map-era').addEventListener('change', function () { mapState.era = $('map-era').value; renderMap(); });
  $('group-by').addEventListener('click', function (e) {
    var b = e.target.closest('[data-by]');
    if (!b) return;
    mapState.by = b.getAttribute('data-by');
    mapState.node = null;
    document.querySelectorAll('#group-by button').forEach(function (x) { x.classList.toggle('on', x === b); });
    renderMap();
  });
  $('map').addEventListener('click', function (e) {
    var t = e.target.closest('.tile');
    if (!t) return;
    if (t.hasAttribute('data-node')) {
      mapState.node = +t.getAttribute('data-node');
      renderMap();
    } else {
      showDetail(+t.getAttribute('data-i'));
    }
  });
  $('crumbs').addEventListener('click', function (e) {
    if (e.target.closest('[data-up]')) {
      mapState.node = null;
      renderMap();
    }
  });
  var timer;
  window.addEventListener('resize', function () {
    clearTimeout(timer);
    timer = setTimeout(renderMap, 150);
  });
  mapState.ready = true;
  renderMap();
}

function mapAnime() {
  var era = mapState.era ? mapState.era.split('-').map(Number) : null;
  return anime.filter(function (a) {
    if (mapState.type && a.type !== mapState.type) return false;
    if (era && (!a.year || a.year < era[0] || a.year > era[1])) return false;
    return true;
  });
}

function nodesFor(list) {
  var nodes = [];
  var names = mapState.by === 'group' ? meta.groups.map(function (g) { return g.name; }) : meta.genres;
  names.forEach(function (name, k) {
    nodes.push({ key: k, name: name, value: 0, scoreSum: 0, scoreW: 0, count: 0, top: null });
  });
  list.forEach(function (a) {
    var keys = mapState.by === 'group' ? [a.group] : a.genres;
    keys.forEach(function (k) {
      var n = nodes[k];
      n.value += a.members;
      n.count += 1;
      if (!n.top) n.top = a;
      if (a.score) {
        n.scoreSum += a.score * a.members;
        n.scoreW += a.members;
      }
    });
  });
  nodes.forEach(function (n) { n.score = n.scoreW ? n.scoreSum / n.scoreW : null; });
  return nodes.filter(function (n) { return n.count > 0; }).sort(function (x, y) { return y.value - x.value; });
}

// squarified treemap: lays items (sorted big to small, with .value) out in the box x, y, w, h
function squarify(items, x, y, w, h) {
  var total = items.reduce(function (s, it) { return s + it.value; }, 0);
  var scale = (w * h) / total;
  var rest = items.map(function (it) { return { item: it, area: it.value * scale }; });
  var out = [];
  var row = [];

  function worst(r, side) {
    var s = 0, mx = 0, mn = Infinity;
    r.forEach(function (c) { s += c.area; mx = Math.max(mx, c.area); mn = Math.min(mn, c.area); });
    return Math.max(side * side * mx / (s * s), (s * s) / (side * side * mn));
  }

  function place(r) {
    var s = r.reduce(function (t, c) { return t + c.area; }, 0);
    if (w >= h) {
      var rw = s / h, cy = y;
      r.forEach(function (c) { var rh = c.area / rw; out.push({ item: c.item, x: x, y: cy, w: rw, h: rh }); cy += rh; });
      x += rw; w -= rw;
    } else {
      var rh = s / w, cx = x;
      r.forEach(function (c) { var cw = c.area / rh; out.push({ item: c.item, x: cx, y: y, w: cw, h: rh }); cx += cw; });
      y += rh; h -= rh;
    }
  }

  while (rest.length) {
    var side = Math.min(w, h);
    var next = rest[0];
    if (!row.length || worst(row.concat([next]), side) <= worst(row, side)) {
      row.push(next);
      rest.shift();
    } else {
      place(row);
      row = [];
    }
  }
  if (row.length) place(row);
  return out;
}

// groups only range from about 7 to 8, single anime from 6 to 9, so each level gets its own scale
function shade(score, lo, hi) {
  if (!score) return { bg: 'var(--tile)', hot: false };
  var t = Math.max(0, Math.min(1, (score - lo) / (hi - lo)));
  var pct = Math.round(t * 100);
  return { bg: 'color-mix(in oklab, var(--accent) ' + pct + '%, var(--tile))', hot: pct > 72 };
}

function sizeClass(r) {
  if (r.w < 34 || r.h < 22) return ' tiny';
  if (r.w < 90 || r.h < 44) return ' small';
  return '';
}

function renderMap() {
  var box = $('map');
  var W = box.clientWidth, H = box.clientHeight;
  var list = mapAnime();
  var nodes = nodesFor(list);
  var html = '';
  var crumbs = '';
  var gap = 2;

  if (mapState.node === null || !nodes.some(function (n) { return n.key === mapState.node; })) {
    mapState.node = null;
    crumbs = '<b>All anime</b> <span class="muted">· ' + fmt(list.length) + ' titles in ' + nodes.length + (mapState.by === 'group' ? ' taste groups' : ' genres') + '</span>';
    squarify(nodes, 0, 0, W, H).forEach(function (r) {
      var n = r.item, c = shade(n.score, 7, 8);
      html += '<button class="tile' + (c.hot ? ' hot' : '') + sizeClass(r) + '" data-node="' + n.key + '" ' +
        'style="left:' + (r.x + gap) + 'px;top:' + (r.y + gap) + 'px;width:' + Math.max(0, r.w - 2 * gap) + 'px;height:' + Math.max(0, r.h - 2 * gap) + 'px;background:' + c.bg + '" ' +
        'title="' + esc(n.name) + ' · ' + n.count + ' anime">' +
        '<span class="t-in"><span class="t-name">' + esc(n.name) + '</span>' +
        '<span class="t-sub">' + fmt(n.count) + ' anime' + (n.score ? ' · ★ ' + n.score.toFixed(2) : '') + '</span>' +
        '<span class="t-sub">e.g. ' + esc(n.top.english || n.top.title) + '</span></span></button>';
    });
  } else {
    var node = nodes.filter(function (n) { return n.key === mapState.node; })[0];
    var limit = W < 500 ? 30 : 60;
    crumbs = '<button type="button" data-up>All anime</button> › <b>' + esc(node.name) + '</b> <span class="muted">· top ' + Math.min(limit, node.count) + ' of ' + fmt(node.count) + '</span>';
    var inside = list.filter(function (a) {
      return mapState.by === 'group' ? a.group === node.key : a.genres.indexOf(node.key) >= 0;
    }).slice(0, limit).map(function (a) { return { a: a, value: a.members }; });
    squarify(inside, 0, 0, W, H).forEach(function (r) {
      var a = r.item.a, c = shade(a.score, 6, 9);
      var big = r.w > 96 && r.h > 120 && a.img;
      var cls = 'tile' + sizeClass(r) + (big ? ' pic' : (c.hot ? ' hot' : '')) + (picks.indexOf(a.i) >= 0 ? ' picked' : '');
      var bg = big ? 'background-image:url(\'' + imgUrl(a) + '\');background-color:var(--muted)' : 'background:' + c.bg;
      html += '<button class="' + cls + '" data-i="' + a.i + '" ' +
        'style="left:' + (r.x + gap) + 'px;top:' + (r.y + gap) + 'px;width:' + Math.max(0, r.w - 2 * gap) + 'px;height:' + Math.max(0, r.h - 2 * gap) + 'px;' + bg + '" ' +
        'title="' + esc(a.title) + (a.score ? ' · ★ ' + a.score : '') + '">' +
        (big && a.score ? '<span class="t-score">★ ' + a.score.toFixed(2) + '</span>' : '') +
        '<span class="t-in"><span class="t-name">' + esc(a.english || a.title) + '</span>' +
        '<span class="t-sub">' + esc(metaLine(a)) + (a.score && !big ? ' · ★ ' + a.score.toFixed(2) : '') + '</span></span></button>';
    });
  }
  box.innerHTML = html;
  $('crumbs').innerHTML = crumbs;
  $('legend-range').textContent = mapState.node === null ? '7 → 8' : '6 → 9';
}

function showDetail(i) {
  var a = anime[i];
  var d = $('detail');
  var tags = a.genres.map(function (g) { return meta.genres[g]; }).concat(a.themes.map(function (t) { return meta.themes[t]; }));
  var picked = picks.indexOf(i) >= 0;
  d.className = 'detail show';
  d.innerHTML = '<div class="d-img">' + imgTag(a) + '</div>' +
    '<div><div class="d-title">' + esc(a.english || a.title) + (a.score ? ' <span class="tag">★ ' + a.score.toFixed(2) + '</span>' : '') + '</div>' +
    '<div class="d-sub">' + (a.english ? esc(a.title) + ' · ' : '') + esc(metaLine(a)) + ' · ' + short(a.members) + ' members</div>' +
    '<div class="d-sub">' + esc(tags.join(', ')) + (a.studios.length ? ' · ' + esc(meta.studios[a.studios[0]]) : '') + '</div></div>' +
    '<div class="d-actions">' +
    '<button class="btn primary" type="button" id="d-add"' + (picked ? ' disabled' : '') + '>' + (picked ? 'In your picks' : 'Add to my picks') + '</button>' +
    '<a class="btn" href="https://myanimelist.net/anime/' + a.mal_id + '" target="_blank" rel="noopener">MyAnimeList ↗</a></div>';
  var b = $('d-add');
  b.addEventListener('click', function () {
    addPick(i);
    b.textContent = 'Added · see Scout ↑';
    b.disabled = true;
  });
}
