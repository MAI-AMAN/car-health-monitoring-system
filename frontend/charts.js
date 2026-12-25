"use strict";
/* Chart.js setup shared by the small live graphs and the history charts. */
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const time = (t, seconds = true) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(seconds && { second: "2-digit" }), hourCycle: "h23" });
const tidy = v => v == null ? "No data" : String(Math.round(v * 100) / 100);

Chart.defaults.font.family = "Geist, system-ui, sans-serif";
Chart.defaults.font.size = 12;
Chart.defaults.animation = false;

/* Dashed limits with their number, and a vertical line under the pointer. */
const guides = {
  id: "guides",
  beforeDatasetsDraw(chart) {
    const { ctx, chartArea: a, scales: { y } } = chart;
    ctx.save();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = css("--reference");
    ctx.setLineDash([6, 4]);
    ctx.font = "500 12px Geist, sans-serif";
    ctx.textAlign = "right";
    ctx.fillStyle = css("--ink-2");
    for (const { value, name } of chart.options.limits || []) {
      if (value < y.min || value > y.max) continue;
      const at = y.getPixelForValue(value);
      ctx.beginPath(); ctx.moveTo(a.left, at); ctx.lineTo(a.right, at); ctx.stroke();
      /* Drawn under the data, so a label never hides a reading. */
      if (chart.options.nameLimits) ctx.fillText(`${name} ${tidy(value)}`, a.right - 3, at - 18 < a.top ? at + 15 : at - 6);
    }
    ctx.restore();
  },
  afterDatasetsDraw(chart) {
    const { ctx, chartArea: a } = chart;
    ctx.save();
    const active = chart.tooltip?.getActiveElements?.()[0];
    if (active) {
      ctx.strokeStyle = css("--reference"); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(active.element.x, a.top); ctx.lineTo(active.element.x, a.bottom); ctx.stroke();
    }
    ctx.restore();
  },
};

function lineChart(canvas, names, unit, small) {
  const colours = ["--series-1", "--series-2"];
  return new Chart(canvas, {
    type: "line",
    data: { datasets: names.map((label, i) => ({
      label, data: [], parsing: false, borderColor: css(colours[i]), borderWidth: 2, borderJoinStyle: "round", borderCapStyle: "round",
      pointRadius: ctx => lonely(ctx) ? 2 : 0, pointBackgroundColor: css(colours[i]), pointHoverRadius: 4, pointHoverBorderWidth: 2, pointHoverBorderColor: css("--card"),
    })) },
    options: {
      responsive: true, maintainAspectRatio: false, limits: [], nameLimits: !small,
      layout: { padding: small ? { top: 4, bottom: 4, left: 1, right: 4 } : 0 },
      interaction: { mode: "nearest", axis: "x", intersect: false },
      scales: {
        x: { type: "linear", display: !small, border: { color: css("--line") }, grid: { display: false },
             ticks: { color: css("--ink-2"), maxTicksLimit: 5, maxRotation: 0, includeBounds: false, callback: v => time(v) } },
        y: { display: !small, grace: small ? 0 : "12%", border: { display: false }, grid: { color: css("--line") },
             ticks: { color: css("--ink-2"), maxTicksLimit: 5 } },
      },
      plugins: {
        legend: { display: false },
        tooltip: { displayColors: names.length > 1, backgroundColor: css("--ink"), titleColor: css("--page"), bodyColor: css("--page"), padding: 8, cornerRadius: 8, caretSize: 0, titleFont: { weight: 500 },
          callbacks: { title: i => i[0] ? time(i[0].parsed.x) : "", label: i => `${names.length > 1 ? i.dataset.label + " " : ""}${tidy(i.parsed.y)} ${unit}` } },
      },
    },
    plugins: [guides],
  });
}

/* A reading with gaps on both sides has no line, so give it a dot. */
function lonely({ dataset, dataIndex: i }) {
  const y = k => dataset?.data[k]?.y;
  return y(i) != null && y(i - 1) == null && y(i + 1) == null;
}

function fillChart(chart, series, limits, floor = 0) {
  series.forEach((points, i) => { chart.data.datasets[i].data = points.map(([x, y]) => ({ x, y: y ?? null })); });
  const all = series.flat(), xs = all.map(p => p[0]), ys = all.map(p => p[1]).filter(v => v != null);
  const scale = chart.options.scales;
  if (xs.length) { scale.x.min = Math.min(...xs); scale.x.max = Math.max(...xs, scale.x.min + 1000); }
  /* Keep sensor noise looking small: never zoom in closer than `floor`. */
  if (ys.length) {
    const low = Math.min(...ys), high = Math.max(...ys), pad = Math.max(0, floor - (high - low)) / 2;
    scale.y.suggestedMin = low - pad; scale.y.suggestedMax = high + pad;
  }
  chart.options.limits = limits;
  chart.update("none");
}
