/* ── When Shift Happens — Dashboard App ─────────────────────── */

const PLATFORM_META = {
  youtube_shorts: { label: 'YouTube Shorts', badge: 'yt', icon: '▶', emoji: '🎬' },
  instagram:      { label: 'Instagram',       badge: 'ig', icon: '◈', emoji: '📸' },
  tiktok:         { label: 'TikTok',          badge: 'tt', icon: '♪', emoji: '🎵' },
  twitter:        { label: 'X / Twitter',     badge: 'tw', icon: '✕', emoji: '🐦' },
};

const CHART_COLORS = {
  youtube_shorts: 'rgba(255,68,68,1)',
  instagram:      'rgba(225,48,108,1)',
  tiktok:         'rgba(105,201,208,1)',
  twitter:        'rgba(29,161,242,1)',
};

let statsData = null;
let currentPlatform = 'all';
let currentMonth = null;
let viewsChart = null;
let engChart = null;

/* ── Bootstrap ─────────────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', async () => {
  initTheme();
  initRefreshButton();
  await loadData();
  initMonthButtons();
  initPlatformButtons();
  render();
});

/* ── Data loading ───────────────────────────────────────────────── */
async function loadData() {
  try {
    const res = await fetch('data/stats.json?t=' + Date.now());
    statsData = await res.json();
    document.getElementById('last-updated').textContent =
      'Updated: ' + (statsData.lastUpdated || '—');
  } catch (e) {
    console.error('Failed to load stats.json:', e);
    statsData = { platforms: {}, lastUpdated: null };
    document.getElementById('last-updated').textContent = 'No data loaded';
  }
}

/* ── Month buttons ──────────────────────────────────────────────── */
function getAvailableMonths() {
  const months = new Set();
  for (const platform of Object.values(statsData.platforms || {})) {
    for (const month of Object.keys(platform)) {
      months.add(month);
    }
  }
  return Array.from(months).sort();
}

function initMonthButtons() {
  const months = getAvailableMonths();
  const container = document.getElementById('month-btns');
  container.innerHTML = '';

  if (months.length === 0) {
    container.innerHTML = '<span style="color:var(--text-muted);font-size:.82rem">No data</span>';
    return;
  }

  // Default to latest month
  currentMonth = months[months.length - 1];

  months.forEach(m => {
    const btn = document.createElement('button');
    btn.className = 'btn' + (m === currentMonth ? ' active' : '');
    btn.dataset.month = m;
    btn.textContent = formatMonthLabel(m);
    btn.addEventListener('click', () => {
      currentMonth = m;
      document.querySelectorAll('#month-btns .btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      render();
    });
    container.appendChild(btn);
  });
}

function formatMonthLabel(ym) {
  const [year, month] = ym.split('-');
  const date = new Date(+year, +month - 1, 1);
  return date.toLocaleString('en-US', { month: 'short', year: 'numeric' });
}

/* ── Platform buttons ───────────────────────────────────────────── */
function initPlatformButtons() {
  document.querySelectorAll('#platform-btns .btn').forEach(btn => {
    btn.addEventListener('click', () => {
      currentPlatform = btn.dataset.platform;
      document.querySelectorAll('#platform-btns .btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      render();
    });
  });
}

/* ── Refresh button ─────────────────────────────────────────────── */
function initRefreshButton() {
  const btn = document.getElementById('refresh-btn');
  if (!btn) return;

  // Hide refresh button when running as a local file (no server)
  if (window.location.protocol === 'file:') {
    btn.style.display = 'none';
    return;
  }

  btn.addEventListener('click', async () => {
    btn.disabled = true;
    btn.classList.add('spinning');
    document.getElementById('last-updated').textContent = 'Fetching…';

    try {
      const res = await fetch('/refresh', { method: 'POST' });
      const data = await res.json();
      if (data.status === 'ok' || data.status === 'skipped') {
        await loadData();
        initMonthButtons();
        render();
      } else {
        document.getElementById('last-updated').textContent = 'Fetch failed — check server logs';
      }
    } catch (e) {
      document.getElementById('last-updated').textContent = 'Could not reach server';
    } finally {
      btn.disabled = false;
      btn.classList.remove('spinning');
    }
  });
}

/* ── Theme ──────────────────────────────────────────────────────── */
function initTheme() {
  const saved = localStorage.getItem('wsh-theme');
  if (saved === 'light') document.body.classList.add('light');
  document.getElementById('theme-toggle').addEventListener('click', () => {
    document.body.classList.toggle('light');
    localStorage.setItem('wsh-theme', document.body.classList.contains('light') ? 'light' : 'dark');
    const btn = document.getElementById('theme-toggle');
    btn.textContent = document.body.classList.contains('light') ? '🌙' : '☀️';
    if (viewsChart) viewsChart.update();
    if (engChart) engChart.update();
  });
}

/* ── Main render ────────────────────────────────────────────────── */
function render() {
  if (!statsData || !currentMonth) return;
  renderSummaryCards();
  renderCharts();
  renderTable();
}

/* ── Helpers ────────────────────────────────────────────────────── */
function getPlatformsToShow() {
  return currentPlatform === 'all'
    ? Object.keys(PLATFORM_META)
    : [currentPlatform];
}

function getMonthData(platform, month) {
  return statsData.platforms?.[platform]?.[month] || { posts: [], totals: { views: 0, likes: 0, comments: 0 } };
}

function fmt(n) {
  if (n === undefined || n === null) return '—';
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M';
  if (n >= 1_000)     return (n / 1_000).toFixed(1) + 'K';
  return n.toLocaleString();
}

function calcEngRate(views, likes, comments) {
  if (!views) return null;
  return ((likes + comments) / views * 100).toFixed(2);
}

function engRateClass(rate) {
  if (!rate) return '';
  const r = parseFloat(rate);
  if (r >= 5) return 'high';
  if (r >= 2) return 'mid';
  return 'low';
}

/* ── Summary cards ──────────────────────────────────────────────── */
function renderSummaryCards() {
  const container = document.getElementById('summary-cards');
  container.innerHTML = '';

  const platforms = getPlatformsToShow();

  // If "all": show aggregate + per-platform
  if (currentPlatform === 'all') {
    let totalViews = 0, totalLikes = 0, totalComments = 0;
    platforms.forEach(p => {
      const d = getMonthData(p, currentMonth);
      totalViews    += d.totals.views    || 0;
      totalLikes    += d.totals.likes    || 0;
      totalComments += d.totals.comments || 0;
    });

    container.appendChild(makeCard('all', 'Total Views',    fmt(totalViews),    formatMonthLabel(currentMonth), '👁'));
    container.appendChild(makeCard('all', 'Total Likes',    fmt(totalLikes),    'across all platforms',         '❤️'));
    container.appendChild(makeCard('all', 'Total Comments', fmt(totalComments), 'across all platforms',         '💬'));
  }

  // Per-platform cards
  platforms.forEach(p => {
    const d = getMonthData(p, currentMonth);
    const meta = PLATFORM_META[p];
    container.appendChild(makeCard(p, meta.label + ' Views',    fmt(d.totals.views),    `${d.posts?.length || 0} posts`, meta.emoji));
    container.appendChild(makeCard(p, meta.label + ' Likes',    fmt(d.totals.likes),    formatMonthLabel(currentMonth), '❤️'));
    container.appendChild(makeCard(p, meta.label + ' Comments', fmt(d.totals.comments), formatMonthLabel(currentMonth), '💬'));
  });
}

function makeCard(platform, label, value, sub, icon) {
  const div = document.createElement('div');
  div.className = 'stat-card';
  div.dataset.platform = platform;
  div.innerHTML = `
    <div class="card-label">${label}</div>
    <div class="card-value">${value}</div>
    <div class="card-sub">${sub}</div>
    <div class="card-platform-badge">${icon}</div>
  `;
  return div;
}

/* ── Charts ─────────────────────────────────────────────────────── */
function renderCharts() {
  renderViewsChart();
  renderEngagementChart();
}

function getChartTextColor() {
  return document.body.classList.contains('light') ? '#666e8a' : '#8890aa';
}

function renderViewsChart() {
  const months = getAvailableMonths();
  const platforms = getPlatformsToShow();
  const textColor = getChartTextColor();

  const datasets = platforms.map(p => ({
    label: PLATFORM_META[p].label,
    data: months.map(m => getMonthData(p, m).totals.views || 0),
    borderColor: CHART_COLORS[p],
    backgroundColor: CHART_COLORS[p].replace('1)', '.15)'),
    tension: 0.4,
    fill: true,
    pointRadius: 5,
    pointHoverRadius: 7,
  }));

  if (viewsChart) viewsChart.destroy();

  const ctx = document.getElementById('views-chart').getContext('2d');
  viewsChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: months.map(formatMonthLabel),
      datasets,
    },
    options: chartOptions(textColor),
  });
}

function renderEngagementChart() {
  const platforms = getPlatformsToShow();
  const textColor = getChartTextColor();

  const data = platforms.map(p => {
    const d = getMonthData(p, currentMonth);
    return d.totals.likes + d.totals.comments || 0;
  });

  if (engChart) engChart.destroy();

  const ctx = document.getElementById('engagement-chart').getContext('2d');
  engChart = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: platforms.map(p => PLATFORM_META[p].label),
      datasets: [{
        data,
        backgroundColor: platforms.map(p => CHART_COLORS[p].replace('1)', '.75)')),
        borderColor: platforms.map(p => CHART_COLORS[p]),
        borderWidth: 1,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: 'bottom',
          labels: { color: textColor, font: { size: 11 }, padding: 12 },
        },
        tooltip: {
          callbacks: {
            label: ctx => ` ${ctx.label}: ${fmt(ctx.parsed)} engagements`,
          },
        },
      },
    },
  });
}

function chartOptions(textColor) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: {
        labels: { color: textColor, font: { size: 11 }, padding: 12 },
      },
      tooltip: {
        callbacks: {
          label: ctx => ` ${ctx.dataset.label}: ${fmt(ctx.parsed.y)} views`,
        },
      },
    },
    scales: {
      x: {
        grid: { color: 'rgba(128,128,128,.1)' },
        ticks: { color: textColor },
      },
      y: {
        grid: { color: 'rgba(128,128,128,.1)' },
        ticks: {
          color: textColor,
          callback: v => fmt(v),
        },
      },
    },
  };
}

/* ── Posts table ────────────────────────────────────────────────── */
function renderTable() {
  const platforms = getPlatformsToShow();
  const tbody = document.getElementById('posts-tbody');
  const empty = document.getElementById('empty-state');
  const table = document.getElementById('posts-table');

  document.getElementById('posts-period-label').textContent = formatMonthLabel(currentMonth);

  const rows = [];

  platforms.forEach(p => {
    const d = getMonthData(p, currentMonth);
    (d.posts || []).forEach(post => {
      rows.push({ platform: p, ...post });
    });
  });

  // Sort by views desc
  rows.sort((a, b) => (b.views || 0) - (a.views || 0));

  document.getElementById('post-count').textContent = rows.length + ' post' + (rows.length !== 1 ? 's' : '');

  if (rows.length === 0) {
    table.classList.add('hidden');
    empty.classList.remove('hidden');
    return;
  }

  table.classList.remove('hidden');
  empty.classList.add('hidden');

  tbody.innerHTML = rows.map(row => {
    const meta = PLATFORM_META[row.platform];
    const engRate = calcEngRate(row.views, row.likes || 0, row.comments || 0);
    const titleHtml = row.url
      ? `<a href="${row.url}" target="_blank" rel="noopener">${escHtml(row.title || 'Untitled')}</a>`
      : `<span class="no-link">${escHtml(row.title || 'Untitled')}</span>`;

    return `<tr>
      <td><span class="platform-badge ${meta.badge}">${meta.icon} ${meta.label}</span></td>
      <td><div class="post-title">${titleHtml}</div></td>
      <td>${row.publishedAt ? formatDate(row.publishedAt) : '—'}</td>
      <td class="num">${fmt(row.views)}</td>
      <td class="num">${fmt(row.likes)}</td>
      <td class="num">${fmt(row.comments)}</td>
      <td class="num">
        ${engRate
          ? `<span class="eng-rate ${engRateClass(engRate)}">${engRate}%</span>`
          : '—'}
      </td>
    </tr>`;
  }).join('');
}

function escHtml(s) {
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function formatDate(iso) {
  try {
    return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
  } catch { return iso; }
}
